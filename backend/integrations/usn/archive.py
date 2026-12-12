"""Read a USN anonymized tournament workbook into the organizer's local catalog."""
from collections import Counter, defaultdict
from datetime import datetime, time, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from statistics import mean
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from backend.judging.collegia import Collegium
from backend.registration.models import (
    Application, ApplicationStatus, AvailabilityBlock, Competition, CompetitionFormat,
    Profile, Role, ScheduledGame,
)


JUDGE = re.compile(r"\bJUDGE_\d+\b")
DATE = re.compile(r"^\s*(\d{2}\.\d{2}\.\d{4})\b")
DATE_IN_ANSWER = re.compile(r"\b(\d{2}\.\d{2}\.\d{4})\b")
INTERVAL = re.compile(r"(\d{1,2}:\d{2})\s*[-–—]\s*(\d{1,2}:\d{2})")
MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
ANSWER_DATE = re.compile(r"\b(\d{1,2}) (" + "|".join(MONTHS) + r") (\d{4})\b", re.I)


def window(day, match):
    return tuple(datetime.combine(day, time.fromisoformat(value.zfill(5)), timezone.utc)
                 for value in match.groups())


def covers(windows, start, end):
    return any(begin <= start and end <= finish for begin, finish in windows)


def open_archive(path):
    try:
        with ZipFile(path) as contents:
            if sum(entry.file_size for entry in contents.infolist()) > 40 * 1024 * 1024:
                raise ValueError("Распакованный архив должен весить не больше 40 МБ.")
        workbook = load_workbook(path, read_only=True, data_only=True)
    except (OSError, BadZipFile, InvalidFileException, KeyError) as exc:
        raise ValueError("Не удалось открыть архив USN.") from exc
    return workbook


def load_archive(path: Path | BytesIO, schedule_sheet: str, answers_sheet: str, panel_size: int, reserve: int,
                 *, express_reserve: int = 1, answers_file: Path | BytesIO | None = None):
    if min(reserve, express_reserve) < 0 or panel_size not in (5, 7, 9):
        raise ValueError("Для архива задайте состав 5, 7 или 9 судей и неотрицательный резерв.")
    from contextlib import ExitStack
    with ExitStack() as stack:
        workbook = open_archive(path)
        stack.callback(workbook.close)
        responses = workbook
        if answers_file is not None:
            responses = open_archive(answers_file)
            stack.callback(responses.close)
            if len(responses.sheetnames) == 1:
                answers_sheet = responses.sheetnames[0]
            elif not answers_sheet:
                raise ValueError("Укажите лист ответов судей во втором файле.")
        if not schedule_sheet and len(workbook.sheetnames) == 1:
            schedule_sheet = workbook.sheetnames[0]
        if schedule_sheet not in workbook or (answers_sheet and answers_sheet not in responses):
            raise ValueError("Проверьте названия листов расписания и ответов судей.")
        return read_archive(workbook, schedule_sheet, answers_sheet, panel_size, reserve, express_reserve, responses)


def read_archive(workbook, schedule_sheet, answers_sheet, panel_size, reserve, express_reserve, responses):
    title, games, historical_judges = read_timing(workbook[schedule_sheet])
    tournament_id = "archive-" + sha256(f"{title}:{games[0].start.date()}".encode()).hexdigest()[:12]
    mixed = len({game.panel_size for game in games if game.panel_size}) > 1
    for game in games:
        game.reserve = express_reserve if mixed and game.panel_size == 5 else reserve
        if not mixed:
            game.panel_size = panel_size
    if not answers_sheet:
        days = sorted({game.start.date() for game in games})
        competition = Competition(id=tournament_id, title=title, format=CompetitionFormat.CLASSIC,
                                  open_roles={}, deadlines={}, days=days, games=games)
        return competition, []

    return read_judges(workbook, responses, answers_sheet, panel_size, reserve, title, games, historical_judges,
                       tournament_id, mixed)


def read_timing(sheet):
    games, historical_judges = [], set()
    day, format_size = None, None
    title = sheet.title
    for row_index, row in enumerate(sheet.iter_rows(min_col=1, max_col=11, values_only=True)):
        value = str(row[0] or "")
        if row_index == 0 and value.upper().startswith("ГРАНД-ФИНАЛ"):
            title = value.strip()
        lowered = value.lower()
        if lowered.startswith("турнир по быстрой"):
            format_size = 5
        elif lowered.startswith("турнир по классической"):
            format_size = 9
        if date := DATE.match(value):
            day = datetime.strptime(date[1], "%d.%m.%Y").date()
        if day and (interval := INTERVAL.match(value)) and isinstance(row[1], (int, float)):
            start, end = window(day, interval)
            number = int(row[1])
            game_title = value[interval.end():].strip() or "Поединок"
            games.append(ScheduledGame(id=f"row-{len(games) + 1}", start=start, end=end,
                                       title=f"{game_title} · №{number}", panel_size=format_size))
        for cell in row[6:]:
            historical_judges.update(JUDGE.findall(str(cell or "")))
    if not games:
        raise ValueError("В листе архива не найдены поединки с датой, временем и номером.")
    if len({game.panel_size for game in games if game.panel_size}) > 1:
        if any(game.panel_size is None for game in games):
            raise ValueError("В смешанном расписании не указан формат части поединков.")
    return title, games, historical_judges


def read_judges(workbook, responses, answers_sheet, panel_size, reserve, title, games, historical_judges, tournament_id, mixed):
    ratings = defaultdict(lambda: defaultdict(list))
    for sheet in ("Оценки ОС", "Оценки КС"):
        source = workbook if sheet in workbook else responses
        if sheet not in source:
            continue
        for judge, *scores in source[sheet].iter_rows(min_row=2, max_col=5, values_only=True):
            if match := JUDGE.search(str(judge or "")):
                for college, score in zip(Collegium, scores):
                    if isinstance(score, (int, float)) and 1 <= score <= 3:
                        ratings[match[0]][college].append(score)

    rows = responses[answers_sheet].values
    header = next(rows, ())
    dated_columns = {}
    for index, cell in enumerate(header):
        if "зарегистрировать меня" not in str(cell).lower():
            continue
        if date := DATE_IN_ANSWER.search(str(cell)):
            dated_columns[index] = datetime.strptime(date[1], "%d.%m.%Y").date()
        elif date := ANSWER_DATE.search(str(cell)):
            dated_columns[index] = datetime(int(date[3]), MONTHS.index(date[2].lower()) + 1, int(date[1])).date()
    judge_column = next((index for index, cell in enumerate(header)
                         if "фамилия имя" in str(cell).lower()), None)
    if judge_column is None or not dated_columns:
        raise ValueError("В листе ответов нужны колонка судьи и колонки доступности с датами.")

    tournament_days = {game.start.date() for game in games}
    rows = list(rows)
    dates_in_header = Counter(dated_columns.values())
    for index, header_day in dated_columns.items():
        if dates_in_header[header_day] == 1 and header_day in tournament_days:
            continue
        stated_days = Counter(datetime.strptime(match[1], "%d.%m.%Y").date()
                              for row in rows if index < len(row)
                              for match in DATE_IN_ANSWER.finditer(str(row[index] or "")))
        known_days = stated_days.keys() & tournament_days
        if len(known_days) == 1:
            dated_columns[index] = next(iter(known_days))

    answers = {}
    for row in rows:
        if judge_column >= len(row) or not (judge := JUDGE.search(str(row[judge_column] or ""))):
            continue
        # Responses sometimes put the second tournament day in a duplicate first-day column.
        # Honor an explicit date in an answer only when it is one of this tournament's days.
        windows = set()
        for index, day in dated_columns.items():
            value = str(row[index] or "") if index < len(row) else ""
            if match := DATE_IN_ANSWER.search(value):
                stated_day = datetime.strptime(match[1], "%d.%m.%Y").date()
                if stated_day in tournament_days:
                    day = stated_day
            windows.update(window(day, interval) for interval in INTERVAL.finditer(value))
        answers[judge[0]] = windows
    if not answers:
        raise ValueError("В листе ответов отсутствуют обезличенные судьи вида JUDGE_001.")

    # Keep a shared availability block when it preserves the game-specific pool.
    # Otherwise use the exact game window without extending any judge's availability.
    intervals = {interval for choices in answers.values() for interval in choices}
    blocks = {}
    for game in games:
        available = {judge for judge, choices in answers.items() if covers(choices, game.start, game.end)}
        matching = [interval for interval in intervals if interval[0] <= game.start and game.end <= interval[1]
                    and all(covers(answers[judge], *interval) for judge in available)]
        start, end = min(matching, key=lambda interval: (interval[1] - interval[0], interval),
                         default=(game.start, game.end))
        block_id = f"archive-{start:%Y%m%d-%H%M}-{end:%H%M}"
        blocks[block_id] = AvailabilityBlock(id=block_id, title=f"{start:%H:%M}–{end:%H:%M} UTC",
                                            start=start, end=end, panel_size=panel_size, reserve=reserve)
        game.block_id = block_id

    applications = []
    timestamp = min(game.start for game in games)
    for judge, windows in answers.items():
        selected = [block.id for block in blocks.values()
                    if covers(windows, block.start, block.end)]
        applications.append(Application(
            id=f"{tournament_id}-{judge}", competition_id=tournament_id, role=Role.VOTER,
            profile=Profile(user_id=judge, email=f"{judge.lower()}@archive.invalid", last_name=judge),
            availability_block_ids=selected, created_at=timestamp, updated_at=timestamp,
            status=ApplicationStatus.CONFIRMED if judge in historical_judges else ApplicationStatus.RECEIVED,
            judge_scores={college: mean(scores) for college, scores in ratings[judge].items()},
        ))
    lowered = title.lower()
    fmt = (CompetitionFormat.EXPRESS if panel_size == 5 and not mixed else
           CompetitionFormat.TEAM if "команд" in lowered else CompetitionFormat.CLASSIC)
    competition = Competition(id=tournament_id, title=title, format=fmt, open_roles={}, deadlines={},
                              days=sorted(tournament_days), games=games, availability_blocks=list(blocks.values()))
    return competition, applications
