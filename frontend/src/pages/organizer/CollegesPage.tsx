import { useParams } from 'react-router-dom';
import { ReviewPage } from './ReviewPage';

export function CollegesPage() {
  const { id } = useParams();
  return <ReviewPage key={id} />;
}
