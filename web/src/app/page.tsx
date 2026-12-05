'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

type Status = 'strong' | 'partial' | 'weak' | 'unknown' | 'needs_review';
type Evidence = {
  evidenceId: string;
  kind: string;
  summary: string;
  sourceUrl: string;
  sourcePath?: string;
  sourceRevision?: string;
};
type Finding = {
  criterionId: string;
  ai: { status: Status; reason: string; evidenceRefs: string[] };
  effective: { status: Status; reason: string; evidenceRefs: string[]; reviewer?: string };
};
type State = {
  candidateId: string;
  jobId: string;
  candidateName: string;
  roleTitle: string;
  criteria: { id: string; label: string }[];
  evidence: Record<string, Evidence>;
  findings: Record<string, Finding>;
  completed: boolean;
  lastSequence: number;
};
type Event = {
  eventId: string;
  sequence: number;
  timestampMs: number;
  type: string;
  payload: Record<string, unknown>;
};
type QualityReport = {
  cohortSize: number;
  criteriaVersions: Record<string, number>;
  evidenceExtraction: { precision: number | null; recall: number | null };
  criterionEvaluation: { precision: number | null; recall: number | null };
  reviewerOverrides: { criteriaTouched: number; evaluatedCriteria: number };
  reproducibility: { verified: boolean };
};

const API = process.env.NEXT_PUBLIC_REPLAY_API_URL || 'http://127.0.0.1:8000';
const JOB = 'backend-engineer';
const candidatePath = (id: string) => `/jobs/${JOB}/candidates/${encodeURIComponent(id)}`;
const percent = (value: number | null) => value === null ? '—' : `${Math.round(value * 100)}%`;
const STATUS: Record<Status, string> = {
  strong: 'Demonstrated',
  partial: 'Partially shown',
  weak: 'Limited evidence',
  unknown: 'Unknown',
  needs_review: 'Needs review',
};
const EVENT: Record<string, string> = {
  candidate_submitted: 'Candidate submitted',
  evidence_extracted: 'Evidence recorded',
  criterion_evaluated: 'Criterion evaluated',
  evaluation_completed: 'Evaluation completed',
  reviewer_override: 'Reviewer changed a finding',
};

async function getJson<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, { cache: 'no-store', ...options });
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || 'The replay service could not respond.');
  return data as T;
}

function Badge({ status }: { status: Status }) {
  return <span className={`badge badge-${status}`}>{STATUS[status]}</span>;
}

export default function Home() {
  const [candidates, setCandidates] = useState<State[]>([]);
  const [candidateId, setCandidateId] = useState<string>('');
  const [events, setEvents] = useState<Event[]>([]);
  const [state, setState] = useState<State | null>(null);
  const [selectedSequence, setSelectedSequence] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [criterionId, setCriterionId] = useState('');
  const [status, setStatus] = useState<Status>('needs_review');
  const [reason, setReason] = useState('');
  const [refs, setRefs] = useState<string[]>([]);
  const [reviewer, setReviewer] = useState('Demo reviewer');
  const [quality, setQuality] = useState<QualityReport | null>(null);
  const [qualityError, setQualityError] = useState('');
  const selectionRef = useRef('');
  const loadGeneration = useRef(0);
  const timelineGeneration = useRef(0);

  const selectCandidate = useCallback((id: string) => {
    selectionRef.current = id;
    loadGeneration.current += 1;
    timelineGeneration.current += 1;
    setEvents([]);
    setState(null);
    setSelectedSequence(null);
    setCandidateId(id);
  }, []);

  const refreshCandidates = useCallback(async () => {
    const rows = await getJson<State[]>(`/jobs/${JOB}/candidates`);
    setCandidates(rows);
  }, []);

  const refreshQuality = useCallback(async () => {
    try {
      setQuality(await getJson<QualityReport>(`/jobs/${JOB}/quality`));
      setQualityError('');
    } catch {
      setQuality(null);
      setQualityError('Benchmark unavailable.');
    }
  }, []);

  useEffect(() => {
    refreshCandidates().catch((e: Error) => setError(e.message));
    refreshQuality();
  }, [refreshCandidates, refreshQuality]);

  useEffect(() => {
    if (!candidateId && candidates[0]) selectCandidate(candidates[0].candidateId);
  }, [candidateId, candidates, selectCandidate]);

  const loadCandidate = useCallback(async (id: string) => {
    const generation = ++loadGeneration.current;
    timelineGeneration.current += 1;
    const history = await getJson<Event[]>(`${candidatePath(id)}/events`);
    if (selectionRef.current !== id || loadGeneration.current !== generation) return;
    const sequence = history.at(-1)?.sequence;
    if (sequence === undefined) throw new Error('No evaluation events were found.');
    const current = await getJson<State>(`${candidatePath(id)}/state?until=${sequence}`);
    if (selectionRef.current !== id || loadGeneration.current !== generation) return;
    setEvents(history);
    setSelectedSequence(current.lastSequence);
    setState(current);
    setCriterionId(current.criteria[0]?.id || '');
    setRefs([]);
    setReason('');
  }, []);

  useEffect(() => {
    if (!candidateId) return;
    setError('');
    loadCandidate(candidateId).catch((e: Error) => {
      if (selectionRef.current === candidateId) setError(e.message);
    });
  }, [candidateId, loadCandidate]);

  async function selectEvent(sequence: number) {
    setError('');
    const id = candidateId;
    loadGeneration.current += 1;
    const generation = ++timelineGeneration.current;
    try {
      const result = await getJson<State>(
        `${candidatePath(id)}/state?until=${sequence}`,
      );
      if (selectionRef.current !== id || timelineGeneration.current !== generation) return;
      setState(result);
      setSelectedSequence(sequence);
    } catch (e) {
      if (selectionRef.current === id && timelineGeneration.current === generation)
        setError((e as Error).message);
    }
  }

  async function saveOverride(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      if (!state || state.candidateId !== candidateId) throw new Error('Reload this candidate before reviewing.');
      await getJson(`${candidatePath(candidateId)}/overrides`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ expectedSequence: state.lastSequence, criterionId, status, reason: reason.trim(), evidenceRefs: refs, reviewer: reviewer.trim() }),
      });
      await Promise.all([
        selectionRef.current === candidateId ? loadCandidate(candidateId) : Promise.resolve(),
        refreshCandidates(),
      ]);
      await refreshQuality();
    } catch (e) {
      if (selectionRef.current === candidateId) setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const selectedEvent = events.find((e) => e.sequence === selectedSequence);
  const isLatest = selectedSequence === events.at(-1)?.sequence;

  return (
    <main className='app'>
      <header className='topbar'>
        <div className='brand'><span className='brand-mark' aria-hidden='true' /> Evaluation Replay</div>
        <span className='sample-pill'>Product preview · Sample data</span>
      </header>

      <div className='intro'>
        <div>
          <h1>Follow the evidence.</h1>
          <p>Inspect each recorded step, then see exactly how a human review changed the assessment.</p>
        </div>
        <div className='role-label'>Backend Engineer <span>·</span> Synthetic role</div>
      </div>

      <section className='quality-panel' aria-labelledby='quality-title'>
        <div className='quality-copy'>
          <h2 id='quality-title'>Synthetic benchmark</h2>
          <p>{quality ? `${quality.cohortSize} labeled sample candidates · Criteria version ${Object.keys(quality.criteriaVersions).join(', ')}` : qualityError || 'Loading benchmark…'}</p>
        </div>
        {quality && <dl className='quality-stats'>
          <div><dt>Evidence precision / recall</dt><dd>{percent(quality.evidenceExtraction.precision)} / {percent(quality.evidenceExtraction.recall)}</dd></div>
          <div><dt>Criterion precision / recall</dt><dd>{percent(quality.criterionEvaluation.precision)} / {percent(quality.criterionEvaluation.recall)}</dd></div>
          <div><dt>Reviewer changes</dt><dd>{quality.reviewerOverrides.criteriaTouched} / {quality.reviewerOverrides.evaluatedCriteria} criteria</dd></div>
          <div><dt>Recorded replay</dt><dd>{quality.reproducibility.verified ? 'Verified' : 'Needs review'}</dd></div>
        </dl>}
        <p className='quality-note'>Authored fixtures only. Processing time, pipeline failure rate, and repeated model consistency are unavailable.</p>
      </section>

      {error && <div className='error' role='alert'>{error} <span>Check that the local API is running.</span></div>}

      <section className='workspace' aria-label='Evaluation workspace'>
        <aside className='candidates-panel'>
          <div className='panel-heading'><h2>Compare candidates</h2><span>{candidates.length}</span></div>
          {candidates.length === 0 && <p className='empty'>No sample evaluations loaded. Import <code>sample/events.json</code> to begin.</p>}
          <div className='candidate-list'>
            {candidates.map((candidate) => (
              <button
                key={candidate.candidateId}
                type='button'
                className={`candidate ${candidate.candidateId === candidateId ? 'selected' : ''}`}
                onClick={() => selectCandidate(candidate.candidateId)}
                aria-pressed={candidate.candidateId === candidateId}
              >
                <strong>{candidate.candidateName}</strong>
                <span>{candidate.criteria.length} criteria · {Object.keys(candidate.evidence).length} evidence items</span>
                <div className='mini-findings'>
                  {candidate.criteria.map((criterion) => {
                    const finding = candidate.findings[criterion.id];
                    return <span key={criterion.id} className={`mini-dot ${finding ? `dot-${finding.effective.status}` : 'dot-empty'}`} title={`${criterion.label}: ${finding ? STATUS[finding.effective.status] : 'Not evaluated'}`} />;
                  })}
                </div>
              </button>
            ))}
          </div>
          <p className='panel-note'>Comparison shows criterion states. No overall score or automatic decision is produced.</p>
        </aside>

        <section className='timeline-panel' aria-label='Evaluation timeline'>
          <div className='panel-heading'><h2>Evaluation history</h2><span>{events.length} events</span></div>
          {state && <p className='panel-subtitle'>{state.candidateName} <span>·</span> Select a step to replay</p>}
          <ol className='timeline'>
            {events.map((event) => (
              <li key={event.eventId}>
                <button type='button' className={`event ${selectedSequence === event.sequence ? 'active' : ''}`} onClick={() => selectEvent(event.sequence)} aria-current={selectedSequence === event.sequence ? 'step' : undefined}>
                  <span className='event-number'>{event.sequence}</span>
                  <span className='event-copy'><strong>{EVENT[event.type] || event.type}</strong><small>{event.type === 'criterion_evaluated' || event.type === 'reviewer_override' ? String(event.payload.criterionId || '') : event.type === 'evidence_extracted' ? String(event.payload.evidenceId || '') : 'Evaluation record'}</small></span>
                </button>
              </li>
            ))}
          </ol>
        </section>

        <section className='detail-panel' aria-label='Evaluation state'>
          <div className='panel-heading'><h2>State at step {selectedSequence ?? '—'}</h2>{state?.completed && <span className='complete'>Complete</span>}</div>
          {selectedEvent && <div className='event-detail'><span>Recorded event</span><strong>{EVENT[selectedEvent.type] || selectedEvent.type}</strong><pre>{JSON.stringify(selectedEvent.payload, null, 2)}</pre></div>}
          {state && <>
            <div className='section-title'><h3>Criteria</h3><span>Finding and source</span></div>
            <div className='findings'>
              {state.criteria.map((criterion) => {
                const finding = state.findings[criterion.id];
                return <article className='finding' key={criterion.id}>
                  <div className='finding-head'><h4>{criterion.label}</h4>{finding ? <Badge status={finding.effective.status} /> : <span className='muted'>Pending</span>}</div>
                  {finding ? <>
                    <p>{finding.effective.reason}</p>
                    {finding.effective.reviewer && <p className='review-change'>Changed by {finding.effective.reviewer} · Original: {STATUS[finding.ai.status]} — {finding.ai.reason}</p>}
                    {finding.effective.evidenceRefs.map((ref) => <a key={ref} className='evidence-link' href={`#evidence-${ref}`}>{ref} ↗</a>)}
                  </> : <p className='muted'>This criterion has not been evaluated at this step.</p>}
                </article>;
              })}
            </div>

            <div className='section-title'><h3>Evidence on record</h3><span>{Object.keys(state.evidence).length} items</span></div>
            {Object.values(state.evidence).length === 0 && <p className='empty'>No evidence has been recorded yet.</p>}
            <div className='evidence-list'>
              {Object.values(state.evidence).map((item) => <article key={item.evidenceId} id={`evidence-${item.evidenceId}`} className='evidence-item'>
                <div><strong>{item.evidenceId}</strong><span>{item.kind}</span></div>
                <p>{item.summary}</p>
                <a href={item.sourceUrl} target='_blank' rel='noopener noreferrer'>{item.sourcePath || item.sourceUrl} ↗</a>
                {item.sourceRevision && <small>Revision: {item.sourceRevision}</small>}
              </article>)}
            </div>

            {isLatest && state.completed && <form className='review-form' onSubmit={saveOverride}>
              <div className='section-title'><h3>Reviewer change</h3><span>Appends an event</span></div>
              <div className='form-grid'>
                <label>Criterion<select value={criterionId} onChange={(e) => { setCriterionId(e.target.value); setRefs([]); }}>{state.criteria.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}</select></label>
                <label>Assessment<select value={status} onChange={(e) => setStatus(e.target.value as Status)}>{Object.entries(STATUS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
              </div>
              <label>Why is this changing?<textarea required maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} placeholder='Explain what the evidence does or does not show.' /></label>
              <fieldset><legend>Evidence references</legend>{Object.values(state.evidence).map((item) => <label key={item.evidenceId} className='checkbox'><input type='checkbox' checked={refs.includes(item.evidenceId)} onChange={() => setRefs((current) => current.includes(item.evidenceId) ? current.filter((x) => x !== item.evidenceId) : [...current, item.evidenceId])} />{item.evidenceId}</label>)}</fieldset>
              <label>Reviewer<input required maxLength={200} value={reviewer} onChange={(e) => setReviewer(e.target.value)} /></label>
              <button className='save' disabled={busy || !reason.trim() || ((status !== 'unknown' && status !== 'needs_review') && refs.length === 0)}>{busy ? 'Saving…' : 'Record reviewer change'}</button>
            </form>}
          </>}
        </section>
      </section>
    </main>
  );
}
