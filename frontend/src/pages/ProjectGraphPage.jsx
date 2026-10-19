import { useParams } from 'react-router-dom';
import LazyProjectedGraph from '../LazyProjectedGraph';

export default function ProjectGraphPage() {
  const { projectId } = useParams();
  return <div style={{ flex: 1, minWidth: 0, minHeight: 0, height: '100%', overflow: 'hidden' }}><LazyProjectedGraph projectId={projectId} /></div>;
}
