import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Badge, Empty, Loading, PageHeader } from '../ui';
import { toast } from '../feedback';
import { authenticatedFetch, formatApiError, useResource } from '../api';
import { apiUrl } from '../config';
import { suggestedQuestions } from '../modelInsights';
import Markdown from '../ui/Markdown';

const STAGE_ACTIVITY = {
  prepare: '正在載入專案設定與資料模型…',
  planning: '正在理解問題並推測資料可能在哪些表…',
  checking_tables: '正在確認哪些資料表真的有問題中的資料…',
  verifying: '正在檢查查到的資料是否足以回答…',
  synthesizing: '正在整理回答…',
};
const cellText = (value) => value == null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value);
const memoryKey = (projectId) => `sogavkg:ask-memory:${projectId}`;
function readTurns(projectId) {
  try {
    const value = JSON.parse(sessionStorage.getItem(memoryKey(projectId)) || '[]');
    return Array.isArray(value) ? value.filter((turn) => typeof turn?.question === 'string' && turn?.response).slice(-12) : [];
  } catch { return []; }
}
function turnsToMessages(turns) {
  return turns.flatMap((turn, index) => [
    { id: `memory-user-${index}`, user: turn.question },
    { id: `memory-answer-${index}`, response: turn.response },
  ]);
}
function turnsToHistory(turns) {
  return turns.slice(-6).flatMap((turn) => {
    const result = turn.response?.result;
    const resultContext = result ? `\n前次查詢資料（只用來理解指代，需要最新資訊時重新查詢）：${JSON.stringify({ entity: result.entity, data: result.data?.slice?.(0, 8), aggregation: result.aggregation }).slice(0, 3500)}` : '';
    return [
      { role: 'user', content: turn.question.slice(0, 6000) },
      { role: 'assistant', content: `${String(turn.response?.reply || '').slice(0, 2500)}${resultContext}`.slice(0, 6000) },
    ];
  }).slice(-12);
}
function compactResponse(response) {
  if (!response || typeof response !== 'object') return response;
  const result = response.result;
  return {
    ...response,
    reply: String(response.reply || '').slice(0, 5000),
    result: result ? { ...result, data: Array.isArray(result.data) ? result.data.slice(0, 20) : result.data,
      display_truncated: Array.isArray(result.data) && result.data.length > 20 } : result,
    verified_aggregations: Array.isArray(response.verified_aggregations) ? response.verified_aggregations.map((item) => ({
      ...item, data: Array.isArray(item.data) ? item.data.slice(0, 50) : item.data,
      display_truncated: Array.isArray(item.data) && item.data.length > 50,
    })) : response.verified_aggregations,
    adaptive_summaries: Array.isArray(response.adaptive_summaries) ? response.adaptive_summaries.slice(0, 20) : [],
    translated_query: response.translated_query ? { tool_calls: (response.translated_query.tool_calls || []).slice(0, 20) } : undefined,
    query_plan: response.query_plan ? { ...response.query_plan, attempts: undefined,
      sub_questions: (response.query_plan.sub_questions || []).slice(0, 12).map((item) => ({ ...item, answer: item.answer ? String(item.answer).slice(0, 500) : item.answer })) } : response.query_plan,
  };
}
function answerText(item) {
  const data = item.response || {};
  const rows = data.result?.data || [];
  const fields = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  const table = rows.length ? `\n\n${fields.join('\t')}\n${rows.map((row) => fields.map((field) => cellText(row[field])).join('\t')).join('\n')}` : '';
  return `${data.reply || item.error || ''}${table}`.trim();
}
function AnswerSources({ data }) {
  const sources = [...new Map((data?.adaptive_summaries || []).filter((step) => step.entity || step.source)
    .map((step) => [`${step.entity || ''}|${step.source || ''}`, step])).values()].slice(0, 6);
  if (!sources.length) return null;
  return <div className="answer-sources" aria-label="資料出處"><span>資料出處</span>{sources.map((step) => <span className="answer-source" key={`${step.entity}|${step.source}`} title={step.source || ''}>{step.entity || '資料'}{step.source ? <small> · {step.source}</small> : null}</span>)}</div>;
}
function AnswerActions({ item, question, onRetry, disabled }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try { await navigator.clipboard.writeText(answerText(item)); setCopied(true); setTimeout(() => setCopied(false), 1800); }
    catch { toast('無法存取剪貼簿，請手動選取文字複製。', 'error'); }
  }
  return <div className="answer-actions">
    <button type="button" className="toolbar-button" onClick={copy}>{copied ? '已複製 ✓' : '複製答案'}</button>
    {question && <button type="button" className="toolbar-button" disabled={disabled} onClick={() => onRetry(question)}>重新查詢</button>}
  </div>;
}
const SUB_STATUS = { pending: '等待中', running: '查詢中', answered: '已完成', failed: '失敗', skipped: '已略過', superseded: '已重新規劃' };
const SUB_MARK = { pending: '·', running: '…', answered: '✓', failed: '!', skipped: '–', superseded: '↻' };
const STAGE_LABEL = { planner: '規劃', agent: '查詢', verifier: '檢查', synthesizer: '整理回答' };
const VERDICT_LABEL = { complete: '資料足以回答', needs_replan: '需要重新規劃', unanswerable: '部分問題無法從資料回答' };
function TableGuesses({ plan }) {
  const guesses = plan?.table_guesses || [];
  const candidates = plan?.candidate_tables || [];
  if (!guesses.length && !candidates.length) return null;
  return <div className="muted" style={{ marginTop: 10 }} aria-label="資料表推測">
    {plan.subject && <div>問題對象：{plan.subject}</div>}
    {guesses.length > 0 && <div>資料表推測：{guesses.map((guess) => guess.table + (guess.matched_entities?.length ? `（→ ${guess.matched_entities.join('、')}）` : '')).join('；')}</div>}
    {candidates.length > 0 && <ul style={{ margin: '6px 0 0', paddingLeft: 20 }}>{candidates.map((item) => <li key={item.entity}>
      {item.confirmed ? '✓' : item.checked ? '✗' : '·'} {item.label}{item.label !== item.entity ? `（${item.entity}）` : ''}
      {item.confirmed ? ` · ${item.property} 找到「${item.matched_value}」` : item.checked ? ' · 沒有找到問題中的值' : item.error ? ` · ${item.error}` : ' · 未檢查'}
    </li>)}</ul>}
  </div>;
}
function PlanSteps({ plan }) {
  const items = plan?.sub_questions || [];
  if (items.length < 2) return null;
  return <ol className="step-list" aria-label="查詢步驟">{items.map((item) => <li key={item.id}><span className="step-number">{SUB_MARK[item.status] || '·'}</span><div><strong>{item.question}</strong><div className="muted">{SUB_STATUS[item.status] || item.status}{item.depends_on?.length ? ` · 需要先完成 ${item.depends_on.join('、')}` : ''}</div>{item.error && <small>{item.error}</small>}</div></li>)}</ol>;
}
function QueryPlanSummary({ plan }) {
  if (!plan || plan.fallback) return null;
  const items = plan.sub_questions || [];
  const verdict = plan.verification?.status;
  return <details style={{ marginTop: 12 }}>
    <summary>查詢規劃{plan.confirmed_tables?.length ? ` · 確認表 ${plan.confirmed_tables.length} 張` : ''}{items.filter((item) => item.status !== 'superseded').length > 1 ? ` · ${items.filter((item) => item.status !== 'superseded').length} 個子問題` : ''}{plan.replans ? ` · 重新規劃 ${plan.replans} 次` : ''}</summary>
    {plan.intent && <p className="muted" style={{ marginTop: 8 }}>理解的問題：{plan.intent}</p>}
    <TableGuesses plan={plan} />
    {verdict && plan.verification?.source !== 'skipped' && <p className="muted">檢查結果：{VERDICT_LABEL[verdict] || verdict}{plan.verification.reason ? `（${plan.verification.reason}）` : ''}</p>}
    {plan.budget_exhausted && <p className="muted">已達查詢時間上限，部分步驟未執行。</p>}
    {items.length > 1 && <ol className="step-list">{items.map((item) => <li key={item.id}><span className="step-number">{SUB_MARK[item.status] || '·'}</span><div><strong>{item.question}</strong><div className="muted">{SUB_STATUS[item.status] || item.status}{item.depends_on?.length ? ` · 依據 ${item.depends_on.join('、')}` : ''}</div>{item.answer && item.status === 'answered' && items.length > 1 && <small style={{ whiteSpace: 'pre-wrap' }}>{item.answer}</small>}{item.error && <small>{item.error}</small>}</div></li>)}</ol>}
  </details>;
}
const formatTokens = (value) => (value === null || value === undefined ? '—' : Number(value).toLocaleString());
function PerformanceSummary({ performance }) {
  const calls = performance.model_call_details || [];
  const hasModelTiming = performance.model_ms !== undefined && performance.model_ms !== null;
  return <details style={{ marginTop: 12 }}>
    <summary>效能摘要 · {performance.total_ms ?? '—'} ms</summary>
    <div className="muted" style={{ marginTop: 8 }}>
      {performance.planning_ms ? <>規劃 {performance.planning_ms} ms · </> : null}
      資料結構檢索 {performance.retrieval_ms ?? performance.initial_schema_ms ?? '—'} ms
      {performance.verification_ms ? <> · 檢查 {performance.verification_ms} ms</> : null}
      {performance.synthesis_ms ? <> · 整理回答 {performance.synthesis_ms} ms</> : null}
      {hasModelTiming
        ? <> · 模型回應 {performance.model_ms} ms（{performance.model_calls ?? calls.length} 次，輸入 {formatTokens(performance.model_input_tokens)} / 輸出 {formatTokens(performance.model_output_tokens)} tokens） · 工具執行 {performance.tool_execution_ms ?? 0} ms（{performance.tool_calls ?? 0} 次）</>
        : <> · AI 與工具流程 {performance.agent_runtime_ms ?? '—'} ms · 工具 {performance.tool_calls ?? 0} 次</>}
      {' '}· 來源讀取 {performance.source_read_ms ?? '—'} ms · 掃描 {performance.source_rows_scanned ?? 0} 列 / {performance.source_cells_read ?? 0} 格
    </div>
    {calls.length > 0 && <ol className="muted" style={{ marginTop: 6, paddingLeft: 20 }}>
      {calls.map((call, index) => <li key={index}>第 {index + 1} 次模型呼叫{call.stage ? `（${STAGE_LABEL[call.stage] || call.stage}）` : ''} · {call.duration_ms ?? '—'} ms · 輸入 {formatTokens(call.input_tokens)} / 輸出 {formatTokens(call.output_tokens)} tokens{call.error ? ` · 失敗（${call.error}）` : ''}</li>)}
    </ol>}
  </details>;
}
function Answer({ item, question, onRetry, busy }) {
  // While the model writes its answer, show the text as it arrives below the finished steps.
  if (item.loading) return <>{!item.draft && <Loading text={item.activity || 'AI 正在查詢資料…'} />}<TableGuesses plan={item.plan} /><PlanSteps plan={item.plan} />{item.trace?.length > 0 && <ol className="step-list">{item.trace.map((step, index) => <li key={index}><span className="step-number">{step.error ? '!' : step.done ? '✓' : '…'}</span><div><strong>{step.entity || step.tool}</strong><div className="muted">{step.source || '正在選擇資料來源'}{step.done ? ` · ${step.count ?? 0} 筆${step.hasMore ? ' · 還有後續資料' : step.complete ? ' · 本次結果完整' : ''}` : ''}</div>{step.error && <small>{step.error}</small>}</div></li>)}</ol>}{item.draft && <Markdown source={item.draft} className="chat-answer-markdown markdown-body" />}</>;
  const data = item.response;
  const rows = data?.result?.data || [];
  const aggregation = data?.result?.aggregation;
  const fields = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  const partial = (!data?.success || item.error) && !!data?.result;
  const performance = data?.query_performance;
  const status = item.cancelled ? '已停止等待' : partial ? '部分結果' : item.error || data?.success === false ? '執行失敗' : data?.type === 'chat' ? '一般回答' : aggregation?.operation === 'row_count' ? '精確計數' : aggregation?.operation === 'group_count' ? '關聯筆數統計' : rows.length ? '查詢結果' : '查無符合資料';
  const returnedCount = Number.isFinite(data?.result?.count) ? data.result.count : rows.length;
  const resultLabel = data?.result?.display_truncated
    ? `顯示前 ${rows.length} 筆，共 ${returnedCount} 筆（聊天記憶僅保留前 20 筆）`
    : data?.result?.has_more
      ? `目前顯示 ${rows.length} 筆，還有後續資料`
      : data?.result?.offset > 0
        ? `目前頁面 ${rows.length} 筆（從第 ${data.result.offset + 1} 筆開始）`
        : data?.result?.complete
          ? `符合條件的完整結果 ${rows.length} 筆`
          : `目前結果 ${rows.length} 筆`;
  return <>
    <Badge tone={item.error || partial || data?.success === false ? 'warning' : 'good'}>{status}</Badge>
    {(item.error || data?.error) && <p role="alert" style={{ color: 'var(--danger)', marginTop: 12 }}>{item.error || data.error}</p>}
    {item.timedOut && item.activity && <p className="muted">最後進度 · {item.activity}</p>}
    {data?.reply && <Markdown source={data.reply} className="chat-answer-markdown markdown-body" />}
    {data?.notice && <p className="muted">{data.notice}</p>}
    <QueryPlanSummary plan={data?.query_plan} />
    {performance && <PerformanceSummary performance={performance} />}
    {partial && <p className="muted">以下為最後成功步驟的資料，可能尚未回答原始問題。</p>}
    {data?.result && (aggregation?.operation === 'row_count' ? <div className="card metric" style={{ marginTop: 14 }}><span>{aggregation.exact ? '符合條件的資料總筆數（精確）' : '符合條件的資料筆數'}</span><strong>{aggregation.value}</strong></div> : <><small>{aggregation?.operation === 'group_count' ? `精確分組統計 · 共 ${aggregation.total_record_count ?? data.result.count ?? rows.length} 筆來源資料` : resultLabel}</small>{rows.length ? <div className="table-scroll" style={{ marginTop: 10 }}><table><thead><tr>{fields.map((field) => <th key={field}>{field === 'related_count' ? '關聯資料筆數' : field === 'value' && aggregation?.operation === 'group_count' ? aggregation.group_by : field === 'count' && aggregation?.operation === 'group_count' ? '筆數' : field}</th>)}</tr></thead><tbody>{rows.map((row, i) => <tr key={i}>{fields.map((field) => <td key={field}>{cellText(row[field])}</td>)}</tr>)}</tbody></table></div> : <p className="muted">此步驟沒有符合的資料，可確認搜尋名稱或調整條件。</p>}</>)}
    {data?.verified_aggregations?.filter((item) => item.aggregation?.operation === 'group_count' && !(aggregation?.operation === 'group_count' && data.result?.entity === item.entity && aggregation.group_by === item.aggregation.group_by)).map((item, index) => <section className="card" style={{ marginTop: 14 }} key={`${item.entity}-${item.aggregation.group_by}-${index}`}><strong>系統精確分組統計 · {item.entity} · {item.aggregation.group_by}</strong><small style={{ display: 'block', marginTop: 5 }}>共統計 {item.aggregation.total_record_count} 筆有效資料{item.display_truncated ? `；以下顯示前 ${item.data.length} 個分組` : ''}</small><div className="table-scroll" style={{ marginTop: 10 }}><table><thead><tr><th>{item.aggregation.group_by}</th><th>筆數</th></tr></thead><tbody>{(item.data || []).map((group, groupIndex) => <tr key={`${String(group.value)}-${groupIndex}`}><td>{cellText(group.value)}</td><td>{group.count}</td></tr>)}</tbody></table></div></section>)}
    {data?.adaptive_summaries?.length > 0 && <details style={{ marginTop: 16 }}><summary>工具查詢紀錄 · {data.adaptive_summaries.length} 次</summary><ol className="step-list">{data.adaptive_summaries.map((step, index) => <li key={step.step_id || index}><span className="step-number">{step.error ? '!' : '✓'}</span><div><strong>{step.entity || step.tool}</strong><div className="muted">{step.source || '來源未提供'} · {step.operation === 'count' ? `精確計數 ${step.result_count} 筆` : `${step.result_count ?? 0} 筆`}{Number.isFinite(step.duration_ms) ? ` · ${step.duration_ms} ms` : ''}</div>{step.error && <small>{step.error}</small>}</div></li>)}</ol></details>}
    {data?.translated_query && <details style={{ marginTop: 12 }}><summary>技術細節</summary><pre>{JSON.stringify(data.translated_query, null, 2)}</pre></details>}
    <AnswerSources data={data} />
    <AnswerActions item={item} question={question} onRetry={onRetry} disabled={busy} />
  </>;
}

export default function AskPage({ projectId }) {
  const [params] = useSearchParams();
  const example = params.get('question') || '';
  const [input, setInput] = useState({ example, value: example });
  const question = input.example === example ? input.value : example;
  const setQuestion = (value) => setInput({ example, value });
  const [messages, setMessages] = useState(() => turnsToMessages(readTurns(projectId)));
  const [busy, setBusy] = useState(false);
  const controller = useRef(null);
  const history = useRef(null);
  const mappings = useResource(`/builder/mappings?project_id=${encodeURIComponent(projectId)}&limit=8`, { timeoutMs: 20000 });
  useEffect(() => setMessages(turnsToMessages(readTurns(projectId))), [projectId]);
  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => { if (history.current) history.current.scrollTop = history.current.scrollHeight; }, [messages]);
  async function submit(event, override) {
    event?.preventDefault();
    const text = (override ?? question).trim();
    if (!text || controller.current) return;
    const previousTurns = readTurns(projectId);
    const current = new AbortController();
    // crypto.randomUUID() is only exposed in secure contexts in some browsers.
    // The app may be opened over plain HTTP on a LAN during demos, so retain a
    // fallback or the submit lock would be set before the chat message exists.
    const id = globalThis.crypto?.randomUUID?.()
      || `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    controller.current = current; setBusy(true); setQuestion('');
    setMessages((items) => [...items, { id: `${id}-user`, user: text }, { id, loading: true, activity: '正在連線至 AI 查詢服務…' }]);
    const update = (values) => setMessages((items) => items.map((item) => item.id === id ? { ...item, ...values, loading: false } : item));
    let idleTimer;
    let timedOut = false;
    const resetIdleTimer = () => {
      clearTimeout(idleTimer);
      idleTimer = setTimeout(() => {
        timedOut = true;
        current.abort();
      }, 120_000);
    };
    resetIdleTimer();
    try {
      const response = await authenticatedFetch(apiUrl('/query/ask/stream'), { method: 'POST', signal: current.signal, credentials: 'include', headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' }, body: JSON.stringify({ question: text, project_id: projectId, conversation_history: turnsToHistory(previousTurns) }) });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(formatApiError(body, response.status, response.headers.get('content-type') || ''));
      }
      if (!response.body) throw new Error('瀏覽器未提供查詢串流，請重新載入頁面。');
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      let finalResponse = null;
      const onEvent = (event) => {
        if (!event?.type) return;
        resetIdleTimer();
        const patch = (change) => setMessages((items) => items.map((item) => item.id === id ? { ...item, ...change(item) } : item));
        const setSubStatus = (plan, ids, status) => plan && ({ ...plan, sub_questions: plan.sub_questions.map((sub) => ids.includes(sub.id) ? { ...sub, status } : sub) });
        if (event.type === 'stage' && STAGE_ACTIVITY[event.stage]) {
          patch(() => ({ activity: STAGE_ACTIVITY[event.stage] }));
        } else if (event.type === 'plan') {
          if (event.fallback) patch(() => ({ activity: '改用單一步驟查詢…' }));
          else patch((item) => ({ activity: '正在依推測比對資料表…', plan: {
            intent: event.intent, subject: event.subject, table_guesses: event.table_guesses, candidate_tables: [],
            sub_questions: [...(item.plan?.sub_questions || []), ...(event.sub_questions || []).map((sub) => ({ id: sub.id, question: sub.question, depends_on: sub.depends_on, status: sub.status || 'pending' }))],
          } }));
        } else if (event.type === 'subquestion_start') {
          patch((item) => ({ activity: `正在查詢：${event.question}`, plan: setSubStatus(item.plan, [event.id], 'running') }));
        } else if (event.type === 'subquestion_complete') {
          patch((item) => ({ plan: item.plan && { ...item.plan, sub_questions: item.plan.sub_questions.map((sub) => sub.id === event.id ? { ...sub, status: event.status, error: event.error } : sub) } }));
        } else if (event.type === 'table_check') {
          patch((item) => ({ plan: { ...(item.plan || { sub_questions: [] }), candidate_tables: event.candidate_tables, confirmed_tables: event.confirmed_tables } }));
        } else if (event.type === 'replan') {
          patch((item) => ({ activity: event.kind === 'tables' ? `推測的資料表都沒有找到，換個方向推測（第 ${event.attempt} 次）…` : `資料不足，正在換一種方式查詢（第 ${event.attempt} 次）…`,
            // A table re-guess replaces steps that never ran; an answer re-plan keeps their history.
            plan: event.kind === 'tables' ? item.plan && { ...item.plan, sub_questions: [] } : setSubStatus(item.plan, event.unanswered || [], 'superseded') }));
        } else if (event.type === 'verification') {
          // The verdict is shown with the final answer.
        } else if (event.type === 'tool_call') {
          const schemaTool = String(event.tool || '').includes('schema');
          const entity = event.entity || (schemaTool ? '相關概念' : event.tool === 'search_vocabulary' ? '詞彙索引' : '資料');
          const activity = schemaTool ? '正在檢索相關概念…' : event.tool === 'vocabulary_prefetch' ? '正在比對問題中的名稱與資料的實際寫法…' : `正在查詢 ${entity}…`;
          setMessages((items) => items.map((item) => item.id === id ? { ...item, activity, trace: [...(item.trace || []), { callId: event.call_id, tool: event.tool, entity, query: event.query }] } : item));
        } else if (event.type === 'tool_result') {
          setMessages((items) => items.map((item) => {
            if (item.id !== id) return item;
            const previous = item.trace || [];
            const finished = previous.findIndex((step) => !step.done && (event.call_id
              ? step.callId === event.call_id : step.tool === event.tool));
            const trace = previous.map((step, index) => index === finished
              ? { ...step, done: true, source: event.source, count: event.count, hasMore: event.has_more, complete: event.complete, error: event.error } : step);
            const pending = trace.find((step) => !step.done);
            let activity = event.tool === 'schema_navigation' ? 'AI 正在選擇概念與查詢方式…' : 'AI 正在判斷下一步或整理結果…';
            if (pending) activity = `正在查詢 ${pending.entity}…`;
            return { ...item, activity, trace };
          }));
        } else if (event.type === 'answer_delta') {
          setMessages((items) => items.map((item) => item.id === id ? { ...item, draft: `${item.draft || ''}${event.text || ''}` } : item));
        } else if (event.type === 'answer_reset') {
          setMessages((items) => items.map((item) => item.id === id ? { ...item, draft: '' } : item));
        } else if (event.type === 'complete') finalResponse = event.response;
        else if (event.type === 'error') throw new Error(event.message || '查詢失敗');
      };
      while (true) {
        const { value, done } = await reader.read();
        buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
        const blocks = buffer.split(/\r?\n\r?\n/);
        buffer = blocks.pop() || '';
        for (const block of blocks) {
          const payload = block.split(/\r?\n/).filter((line) => line.startsWith('data:')).map((line) => line.slice(5).trim()).join('\n');
          if (payload) onEvent(JSON.parse(payload));
        }
        if (done) break;
      }
      if (finalResponse) {
        const displayTurns = [...previousTurns, { question: text, response: finalResponse }].slice(-12);
        const memoryTurns = [...previousTurns, { question: text, response: compactResponse(finalResponse) }].slice(-12);
        try { sessionStorage.setItem(memoryKey(projectId), JSON.stringify(memoryTurns)); } catch { /* Browser storage can be disabled or full. */ }
        setMessages(turnsToMessages(displayTurns));
      }
      else if (!current.signal.aborted) throw new Error('查詢串流提前結束，沒有收到完成結果。');
    } catch (error) {
      if (timedOut) update({ timedOut: true, error: 'AI 查詢已超過 120 秒未回報進度，請稍後重試。' });
      else update(current.signal.aborted ? { cancelled: true, error: '已停止等待此回應；伺服器端的查詢可能仍在執行。' } : { error: error.message });
    } finally {
      clearTimeout(idleTimer);
      if (controller.current === current) controller.current = null;
      setBusy(false);
    }
  }
  return <section className="chat-page">
    <PageHeader title="AI 查詢" description="可以接續前一題追問；需要最新資料時，AI 會重新查詢來源。" actions={<button disabled={busy || !messages.length} onClick={() => { try { sessionStorage.removeItem(memoryKey(projectId)); } catch { /* Storage is optional. */ } setMessages([]); }}>清除對話</button>} />
    <div className="chat-history" ref={history}>
      {!messages.length && <><Empty title="從你的資料開始提問">可描述要查詢的資料類型、條件與希望取得的欄位；跨來源問題需要已設定的資料關係。</Empty>
        {!!suggestedQuestions(mappings.data?.mappings).length && <div className="chat-suggestions" aria-label="建議問題">{suggestedQuestions(mappings.data?.mappings).map((text) => <button type="button" key={text} onClick={() => text.includes('請填入') ? setQuestion(text) : submit(null, text)}>{text}<span aria-hidden="true">↗</span></button>)}</div>}
        {mappings.data && !mappings.data.mappings?.length && <Link to={`/projects/${projectId}/build`}>先設定資料模型 →</Link>}
      </>}
      {messages.map((item, index) => <article className={`chat-message ${item.user ? 'chat-user' : ''}`} key={item.id}>{item.user ? <div style={{ whiteSpace: 'pre-wrap' }}>{item.user}</div> : <Answer item={item} question={messages[index - 1]?.user} busy={busy} onRetry={(text) => submit(null, text)} />}</article>)}
    </div>
    <form className="chat-composer" onSubmit={submit}>
      <textarea aria-label="查詢問題" placeholder="輸入問題，例如：列出指定資料類型的資料…" value={question} onChange={(event) => setQuestion(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); event.currentTarget.form.requestSubmit(); } }} />
      {busy ? <button type="button" onClick={() => controller.current?.abort()}>停止等待</button> : <button className="primary" disabled={!question.trim()}>送出查詢</button>}
    </form><small style={{ marginTop: 7 }}>Enter 送出 · Shift + Enter 換行。結果請配合來源資料與查詢過程確認。</small>
  </section>;
}
