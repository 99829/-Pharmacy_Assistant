import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { errorMessage, get, post } from '../api'
import { DataTable, Drawer, KpiCard, PageHeader } from '../components/ui'
import { formatDateTime } from '../format'

const EXAMPLES = ['azee side effects?', 'dolo 650 kab use karte hai', 'pan 40 with clopidogrel?', 'how to store augmentin', 'metformin in pregnancy?']

function Playground() {
  const [q, setQ] = useState(EXAMPLES[0])
  const ask = useMutation({ mutationFn: (question) => post('/api/admin/kb/ask', { question }) })
  const s = ask.data?.steps
  return (
    <div className="card mb-6 p-4">
      <div className="mb-2 font-semibold">🔎 Ask playground</div>
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); ask.mutate(q) }}>
        <input className="input" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="btn-primary" disabled={ask.isPending}>{ask.isPending ? 'Thinking…' : 'Ask'}</button>
      </form>
      <div className="mt-2 flex flex-wrap gap-1">
        {EXAMPLES.map((e) => <button key={e} onClick={() => { setQ(e); ask.mutate(e) }} className="rounded-full border border-emerald-300 px-2 py-0.5 text-xs text-emerald-800 hover:bg-emerald-50">{e}</button>)}
      </div>
      {ask.error && <p className="mt-2 text-sm text-rose-600">{errorMessage(ask.error)}</p>}
      {ask.data && (
        <div className="mt-4 grid gap-4 lg:grid-cols-2">
          <div>
            <div className="mb-1 text-xs font-semibold uppercase text-slate-500">Answer</div>
            <div className="whitespace-pre-wrap rounded-lg bg-emerald-50 p-3 text-sm">{ask.data.answer}</div>
            {s && !s.safety && (
              <div className="mt-3 space-y-1 text-xs text-slate-600">
                <div><b>Intent:</b> {s.understanding.intent} · <b>info:</b> {s.understanding.info_types.join(', ') || '—'}</div>
                <div><b>Medicines:</b> {s.medicines.join(', ') || '—'} → <b>ingredients:</b> {s.ingredients?.join(', ') || 'all'}</div>
                <div><b>Sections:</b> {s.sections?.join(', ') || 'all'}</div>
                <div><b>Rewritten query:</b> <span className="font-mono">{s.query}</span></div>
                <div><b>Relevance gate</b> (cosine ≥ {s.min_score}): {s.gate_passed ? '✅ passed' : '⛔ blocked'} · {s.total_ms} ms</div>
              </div>
            )}
          </div>
          <div>
            <div className="mb-1 text-xs font-semibold uppercase text-slate-500">Retrieved chunks (hybrid: embeddings + BM25 → RRF)</div>
            <div className="max-h-96 space-y-2 overflow-y-auto">
              {s?.retrieved?.map((h, i) => (
                <div key={h.chunk_id} className={`rounded-md border p-2 text-xs ${i < 4 && s.gate_passed ? 'border-emerald-300' : 'border-slate-200 opacity-70'}`}>
                  <div className="mb-1 flex justify-between font-mono"><span>[{i + 1}] {h.ingredient} · {h.section}</span><span>cos {h.cosine} · rrf {h.rrf}</span></div>
                  <div className="line-clamp-4 text-slate-600">{h.text}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default function KnowledgeBase() {
  const [doc, setDoc] = useState(null)
  const { data: cov } = useQuery({ queryKey: ['kb', 'coverage'], queryFn: () => get('/api/admin/kb/coverage') })
  const { data: docs } = useQuery({ queryKey: ['kb', 'docs'], queryFn: () => get('/api/admin/kb/documents') })
  const { data: chunks } = useQuery({ queryKey: ['kb', 'chunks', doc?.id], queryFn: () => get(`/api/admin/kb/documents/${doc.id}/chunks`), enabled: !!doc })
  return (
    <div>
      <PageHeader title="Knowledge Base" />
      <div className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <KpiCard label="Ingredients covered" value={cov ? `${cov.covered} / ${cov.ingredients}` : '…'} tone="emerald" />
        <KpiCard label="Documents" value={docs?.length ?? '…'} hint="FDA labels + manual notes" />
        <KpiCard label="Chunks" value={cov?.chunks ?? '…'} hint="searchable passages" />
        <KpiCard label="No source" value={cov?.missing.length ?? '…'} hint={cov?.missing.slice(0, 4).join(', ')} tone={cov?.missing.length ? 'amber' : 'slate'} />
      </div>
      <Playground />
      <DataTable rows={docs} onRowClick={setDoc}
        columns={[
          { key: 'ingredient_key', label: 'Ingredient', render: (d) => <span className="font-medium">{d.ingredient_key}</span> },
          { key: 'title', label: 'Document' },
          { key: 'source', label: 'Source', render: (d) => <span className={`text-xs ${d.source === 'MANUAL' ? 'text-amber-700' : 'text-sky-700'}`}>{d.source}</span> },
          { key: 'label_date', label: 'Label date' },
          { key: 'chunks', label: 'Chunks', className: 'text-right' },
          { key: 'fetched_at', label: 'Fetched', render: (d) => formatDateTime(d.fetched_at) },
        ]}
      />
      <Drawer open={!!doc} onClose={() => setDoc(null)} title={doc?.title}>
        {doc?.url && <a href={doc.url} target="_blank" rel="noreferrer" className="mb-3 block text-sm text-emerald-700 hover:underline">Open on DailyMed ↗</a>}
        <div className="space-y-2">
          {chunks?.map((c) => (
            <div key={c.id} className="rounded-md border border-slate-200 p-2 text-xs">
              <div className="mb-1 font-mono text-slate-500">#{c.id} · {c.section} · part {c.chunk_index + 1}</div>
              <div className="whitespace-pre-wrap">{c.text}</div>
            </div>
          ))}
        </div>
      </Drawer>
    </div>
  )
}
