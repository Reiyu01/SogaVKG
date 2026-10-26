import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Badge, Empty, Loading, PageHeader } from '../ui';
import { request, useResource } from '../api';
import { suggestedQuestions } from '../modelInsights';

const cellText = (value) => value == null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value);
function Answer({ item }) {
  if (item.loading) return <Loading text="正在規劃與執行查詢…" />;
  const data = item.response;
  const rows = data?.result?.data || [];
  const aggregation = data?.result?.aggregation;
  const fields = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  const partial = (!data?.success || item.error) && !!data?.result;
  const status = item.cancelled ? '已停止等待' : partial ? '部分結果' : item.error || data?.success === false ? '執行失敗' : data?.type === 'chat' ? '一般回答' : aggregation?.operation === 'row_count' ? '精確計數' : aggregation?.operation === 'group_count' ? '關聯筆數統計' : rows.length ? '查詢結果' : '查無符合資料';
  return <>
    <Badge tone={item.error || partial || data?.success === false ? 'warning' : 'good'}>{status}</Badge>
    {(item.error || data?.error) && <p role="alert" style={{ color: '#b42318', marginTop: 12 }}>{item.error || data.error}</p>}
    {data?.reply && <p style={{ whiteSpace: 'pre-wrap', marginTop: 12 }}>{data.reply}</p>}
    {data?.notice && <p className="muted">{data.notice}</p>}
    {partial && <p className="muted">以下為最後成功步驟的資料，可能尚未回答原始問題。</p>}
    {data?.result && (aggregation?.operation === 'row_count' ? <div className="card metric" style={{ marginTop: 14 }}><span>{aggregation.exact ? '符合條件的資料總筆數（精確）' : '符合條件的資料筆數'}</span><strong>{aggregation.value}</strong></div> : <><small>{aggregation?.operation === 'group_count' ? `已統計 ${data.result.count ?? rows.length} 筆來源資料` : `目前結果 ${data.result.count ?? rows.length} 筆`}</small>{rows.length ? <div className="table-scroll" style={{ marginTop: 10 }}><table><thead><tr>{fields.map((field) => <th key={field}>{field === 'related_count' ? '關聯資料筆數' : field}</th>)}</tr></thead><tbody>{rows.map((row, i) => <tr key={i}>{fields.map((field) => <td key={field}>{cellText(row[field])}</td>)}</tr>)}</tbody></table></div> : <p className="muted">此步驟沒有符合的資料，可確認搜尋名稱或調整條件。</p>}</>)}
    {data?.adaptive_summaries?.length > 0 && <details style={{ marginTop: 16 }}><summary>查詢過程 · {data.adaptive_summaries.filter((step) => step.step_id).length} 個步驟</summary><ol className="step-list">{data.adaptive_summaries.map((step, index) => <li key={step.step_id || index}><span className="step-number">{step.step_id ? '✓' : '!'}</span><div>{step.step_id ? <><strong>{step.entity}</strong><div className="muted">{step.source || '來源未提供'} · {step.operation === 'row_count' ? `精確計數 ${step.result_count} 筆` : step.operation === 'group_count' ? `按關聯鍵統計 ${step.result_count} 筆來源資料` : `${step.result_count} 筆`}</div><small>{step.operation === 'group_count' ? '關聯筆數統計已完成' : step.handoff?.allowed ? '有可用的後續資料關係' : '此步沒有後續資料關係'}</small></> : <span>{step.rejected || '查詢提案未通過'}{step.attempts > 1 ? `（共 ${step.attempts} 次）` : ''}</span>}</div></li>)}</ol></details>}
    {data?.translated_query && <details style={{ marginTop: 12 }}><summary>技術細節</summary><pre>{JSON.stringify(data.translated_query, null, 2)}</pre></details>}
  </>;
}

export default function AskPage({ projectId }) {
  const [params] = useSearchParams();
  const example = params.get('question') || '';
  const [input, setInput] = useState({ example, value: example });
  const question = input.example === example ? input.value : example;
  const setQuestion = (value) => setInput({ example, value });
  const [messages, setMessages] = useState([]);
  const [busy, setBusy] = useState(false);
  const controller = useRef(null);
  const history = useRef(null);
  const mappings = useResource(`/builder/mappings?project_id=${projectId}`);
  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => { if (history.current) history.current.scrollTop = history.current.scrollHeight; }, [messages]);
  async function submit(event) {
    event.preventDefault();
    const text = question.trim();
    if (!text || controller.current) return;
    const current = new AbortController();
    // crypto.randomUUID() is only exposed in secure contexts in some browsers.
    // The app may be opened over plain HTTP on a LAN during demos, so retain a
    // fallback or the submit lock would be set before the chat message exists.
    const id = globalThis.crypto?.randomUUID?.()
      || `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    controller.current = current; setBusy(true); setQuestion('');
    setMessages((items) => [...items, { id: `${id}-user`, user: text }, { id, loading: true }]);
    const update = (values) => setMessages((items) => items.map((item) => item.id === id ? { ...item, ...values, loading: false } : item));
    try {
      const response = await request('/query/ask', { method: 'POST', signal: current.signal, body: JSON.stringify({ question: text, project_id: projectId }) });
      update({ response });
    } catch (error) {
      update(current.signal.aborted ? { cancelled: true, error: '已停止等待此回應；伺服器端的查詢可能仍在執行。' } : { error: error.message });
    } finally { if (controller.current === current) controller.current = null; setBusy(false); }
  }
  return <section className="chat-page">
    <PageHeader eyebrow="ASK YOUR DATA" title="AI 查詢" description="依專案的資料類型與關係查詢。每次提問獨立執行，請包含完整的搜尋條件。" actions={<button disabled={busy || !messages.length} onClick={() => setMessages([])}>清除畫面</button>} />
    <div className="chat-history" ref={history}>
      {!messages.length && <><Empty title="從你的資料開始提問">可描述要查詢的資料類型、條件與希望取得的欄位；跨來源問題需要已設定的資料關係。</Empty>
        {suggestedQuestions(mappings.data?.mappings).map((text) => <button key={text} style={{ display: 'block', marginBottom: 10, textAlign: 'left' }} onClick={() => setQuestion(text)}>{text} ↗</button>)}
        {!mappings.loading && !mappings.data?.mappings?.length && <Link to={`/projects/${projectId}/build`}>先設定資料模型 →</Link>}
      </>}
      {messages.map((item) => <article className={`chat-message ${item.user ? 'chat-user' : ''}`} key={item.id}>{item.user ? <div style={{ whiteSpace: 'pre-wrap' }}>{item.user}</div> : <Answer item={item} />}</article>)}
    </div>
    <form className="chat-composer" onSubmit={submit}>
      <textarea aria-label="查詢問題" placeholder="輸入問題，例如：列出指定資料類型的資料…" value={question} onChange={(event) => setQuestion(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form.requestSubmit(); } }} />
      {busy ? <button type="button" onClick={() => controller.current?.abort()}>停止等待</button> : <button className="primary" disabled={!question.trim()}>送出查詢</button>}
    </form><small style={{ marginTop: 7 }}>Enter 送出 · Shift + Enter 換行。結果請配合來源資料與查詢過程確認。</small>
  </section>;
}
