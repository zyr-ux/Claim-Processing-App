import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { api, idempotencyKey, setCsrf } from './api'
import type { Assessment, Claim, ClaimPolicyOption, Evidence, EvidenceRequest, Session } from './api'
import './App.css'

const rates = [
  { code: 'BUMP-F', label: 'Front bumper repair' }, { code: 'BUMP-R', label: 'Rear bumper repair' },
  { code: 'LAMP-F', label: 'Front headlamp replacement' }, { code: 'LAMP-R', label: 'Rear lamp replacement' },
  { code: 'FENDER', label: 'Front fender repair' }, { code: 'DOOR', label: 'Door panel repair' },
  { code: 'WINDSCREEN', label: 'Windscreen replacement' }, { code: 'MIRROR', label: 'Side mirror replacement' },
]
const photoCategories = new Set(['front_or_overall', 'damage_closeup', 'side_or_opposite'])
const statusLabels: Record<string, string> = {
  draft: 'Draft', submitted: 'Submitted', validating: 'Validating', pending_information: 'Information needed',
  under_assessment: 'Under assessment', pending_review: 'Awaiting supervisor review', approved_for_progression: 'Approved for progression',
  returned_for_information: 'Returned for information', escalated: 'Escalated for review', closed: 'Closed',
}
const today = new Date().toISOString().slice(0, 10)
const blankClaim = {
  policy_number: '', vehicle_registration: '', incident_date: today, incident_type: 'collision' as const,
  incident_time: '12:00', incident_description: '', incident_location: '', driver_name: '',
  driver_license_number: '', third_party_involved: false, police_report_required: false, third_party_contact: '',
}
type NewClaim = Omit<typeof blankClaim, 'incident_type'> & { incident_type: 'collision' | 'theft' }

function errorText(error: unknown) { return error instanceof Error ? error.message : 'Something went wrong. Please try again.' }
function money(value: unknown) {
  if (value === null || value === undefined) return 'Unknown'
  const parsed = Number(value)
  return Number.isFinite(parsed) ? new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(parsed) : String(value)
}
function formatFileSize(sizeBytes: number) {
  return sizeBytes < 1024 * 1024
    ? sizeBytes < 1024 ? '<1 KB' : `${Math.round(sizeBytes / 1024)} KB`
    : `${(sizeBytes / 1024 / 1024).toFixed(1)} MB`
}
function collectObservations(groups: Record<string, any>[]) {
  const items = groups.flatMap(group => {
    const payload = group.observations ?? group
    const observations = Array.isArray(payload.observations) ? payload.observations : []
    return observations.map((observation: Record<string, any>) => ({
      ...observation,
      evidence_id: group.evidence_id ?? observation.image_id,
    }))
  })
  return [...new Map(items.map(item => [`${item.evidence_id}:${item.component}:${item.damage_type}:${item.visible_evidence}`, item])).values()]
}
function statusClass(status: string) {
  if (['approved_for_progression'].includes(status)) return 'approved'
  if (['pending_information', 'returned_for_information'].includes(status)) return 'attention'
  if (['closed'].includes(status)) return 'closed'
  return 'in-progress'
}

export default function App() {
  const [session, setSession] = useState<Session | null>(null)
  const [initializing, setInitializing] = useState(true)
  const [claims, setClaims] = useState<Claim[]>([])
  const [selected, setSelected] = useState<Claim | null>(null)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const refreshClaims = useCallback(async () => {
    const page = await api<{ items: Claim[] }>('/claims?limit=100')
    setClaims(page.items)
    setSelected(current => current ? page.items.find(claim => claim.id === current.id) ?? current : null)
  }, [])

  useEffect(() => {
    api<Session>('/sessions/current').then(async current => {
      setCsrf(current.csrf_token)
      const page = await api<{ items: Claim[] }>('/claims?limit=100')
      setClaims(page.items)
      setSession(current)
    }).catch(() => setCsrf('')).finally(() => setInitializing(false))
  }, [])

  async function signIn(email: string, password: string) {
    setBusy(true); setError('')
    try {
      const current = await api<Session>('/sessions', { method: 'POST', body: JSON.stringify({ email, password }) })
      setCsrf(current.csrf_token)
      const page = await api<{ items: Claim[] }>('/claims?limit=100')
      setClaims(page.items); setSession(current); setNotice(`Welcome back, ${current.full_name.split(' ')[0]}.`)
    } catch (error) { setError(errorText(error)) } finally { setBusy(false) }
  }

  async function signOut() {
    try { await api('/sessions/current', { method: 'DELETE' }) } catch { /* Expired sessions are already signed out. */ }
    setSession(null); setClaims([]); setSelected(null); setCsrf(''); setNotice('You have been signed out.')
  }

  async function openClaim(claim: Claim) {
    setError(''); setNotice('')
    try { setSelected(await api<Claim>(`/claims/${claim.id}`)) } catch (error) { setError(errorText(error)) }
  }

  if (initializing) return <div className="startup"><span className="brand-mark">C</span><span>Preparing your secure workspace…</span></div>
  if (!session) return <SignIn onSignIn={signIn} busy={busy} error={error} notice={notice} />

  return <div className="app-shell">
    <header className="topbar">
      <button className="brand" onClick={() => setSelected(null)} aria-label="Clearpath home"><span className="brand-mark">C</span><span>clearpath<span className="brand-light"> / claims</span></span></button>
      <div className="topbar-right"><span className="secure-label"><span className="secure-dot" /> Secure workspace</span><span className="avatar">{session.full_name.split(' ').map(part => part[0]).slice(0, 2).join('')}</span><div className="user-meta"><strong>{session.full_name}</strong><small>{session.role.replace('_', ' ')}</small></div><button className="signout" onClick={signOut}>Sign out</button></div>
    </header>
    <main className="workspace">
      {notice && <div className="toast success"><span>✓</span>{notice}<button onClick={() => setNotice('')} aria-label="Dismiss">×</button></div>}
      {error && <div className="toast error"><span>!</span>{error}<button onClick={() => setError('')} aria-label="Dismiss">×</button></div>}
      {selected ? <ClaimDetail claim={selected} session={session} onBack={() => setSelected(null)} onDeleted={async message => { setSelected(null); setNotice(message); await refreshClaims() }} onChange={async message => { setNotice(message); await refreshClaims(); const fresh = await api<Claim>(`/claims/${selected.id}`); setSelected(fresh) }} onError={setError} />
        : session.role === 'claimant' ? <ClaimantHome claims={claims} onOpen={openClaim} onCreated={async claim => { await refreshClaims(); setSelected(claim); setNotice('Your draft is saved. Add the photos and submit when ready.') }} onError={setError} />
          : <StaffHome session={session} claims={claims} onOpen={openClaim} onRetry={() => refreshClaims().catch(err => setError(errorText(err)))} />}
    </main>
    <footer className="app-footer"><span>Clearpath Motor Claims</span><span>For assessment purposes only · Synthetic demo data</span></footer>
  </div>
}

function SignIn({ onSignIn, busy, error, notice }: { onSignIn: (email: string, password: string) => void; busy: boolean; error: string; notice: string }) {
  const [email, setEmail] = useState(''); const [password, setPassword] = useState('')
  return <main className="login-page">
    <section className="login-aside"><div className="aside-brand"><span className="brand-mark">C</span> clearpath</div><div className="aside-content"><span className="eyebrow">MOTOR CLAIMS, MADE CLEAR</span><h1>A clearer path<br />through your claim.</h1><p>One place to submit evidence, follow progress and understand the next step.</p><div className="aside-points"><span><b>01</b> Tell us what happened</span><span><b>02</b> Add your supporting photos</span><span><b>03</b> Follow your claim review</span></div></div><div className="aside-bottom">Private demo workspace <span>·</span> Secure sign-in</div></section>
    <section className="login-main"><div className="login-card-wrap"><div className="mobile-brand"><span className="brand-mark">C</span> clearpath</div><span className="eyebrow">WELCOME BACK</span><h2>Sign in to your account</h2><p className="login-subtitle">Use the demo account credentials provided by your workspace administrator.</p>
      {notice && <div className="inline-alert good">{notice}</div>}{error && <div className="inline-alert bad">{error}</div>}
      <form onSubmit={event => { event.preventDefault(); onSignIn(email, password) }} className="form-stack">
        <label>Email address<input autoComplete="username" type="email" value={email} onChange={event => setEmail(event.target.value)} placeholder="name@example.test" required /></label>
        <label>Password<input autoComplete="current-password" type="password" value={password} onChange={event => setPassword(event.target.value)} placeholder="Enter your password" required /></label>
        <button className="button primary full" disabled={busy}>{busy ? <><span className="spinner" /> Signing in…</> : 'Sign in'}<span aria-hidden="true">→</span></button>
      </form><div className="login-note"><span className="lock">⌑</span><span>Your account and claim information are stored securely in the claims database. No public registration is enabled for this demo.</span></div>
    </div><div className="login-foot">Motor claim processing assistant <span>·</span> Synthetic demo</div></section>
  </main>
}

function ClaimantHome({ claims, onOpen, onCreated, onError }: { claims: Claim[]; onOpen: (claim: Claim) => void; onCreated: (claim: Claim) => void; onError: (message: string) => void }) {
  const [showForm, setShowForm] = useState(false); const [busy, setBusy] = useState(false)
  const [form, setForm] = useState<NewClaim>(blankClaim)
  const [policies, setPolicies] = useState<ClaimPolicyOption[]>([])
  const [selectedPolicyId, setSelectedPolicyId] = useState('')
  const [loadingPolicies, setLoadingPolicies] = useState(true)
  useEffect(() => {
    api<ClaimPolicyOption[]>('/claims/policies/mine')
      .then(items => {
        setPolicies(items)
        if (items.length === 1) {
          setSelectedPolicyId(items[0].id)
          setForm(current => ({ ...current, policy_number: items[0].policy_number, vehicle_registration: items[0].vehicle_registration }))
        }
      })
      .catch(error => onError(errorText(error)))
      .finally(() => setLoadingPolicies(false))
  }, [onError])
  const activeCount = claims.filter(claim => !['closed', 'approved_for_progression'].includes(claim.status)).length
  const selectedPolicy = policies.find(policy => policy.id === selectedPolicyId)

  function selectPolicy(policyId: string) {
    const policy = policies.find(item => item.id === policyId)
    setSelectedPolicyId(policyId)
    setForm(current => ({
      ...current,
      policy_number: policy?.policy_number ?? '',
      vehicle_registration: policy?.vehicle_registration ?? '',
    }))
  }

  async function createClaim(event: FormEvent) {
    event.preventDefault(); setBusy(true); onError('')
    try {
      const created = await api<Claim>('/claims', { method: 'POST', headers: { 'Idempotency-Key': idempotencyKey() }, body: JSON.stringify({ ...form, driver_license_number: form.driver_license_number || null, third_party_contact: form.third_party_contact || null }) })
      onCreated(created)
    } catch (error) { onError(errorText(error)) } finally { setBusy(false) }
  }
  return <>
    <section className="page-heading"><div><span className="eyebrow">CLAIMANT PORTAL</span><h1>Your claims</h1><p>Submit a claim, add your photos and keep track of what happens next.</p></div><button className="button primary" onClick={() => setShowForm(value => !value)}><span className="plus">＋</span> Start a claim</button></section>
    <section className="stat-row"><div className="stat-card"><span className="stat-icon green">◷</span><div><strong>{activeCount}</strong><span>In progress</span></div></div><div className="stat-card"><span className="stat-icon blue">▧</span><div><strong>{claims.length}</strong><span>Total claims</span></div></div><div className="stat-card stat-note"><span className="status-dot" />Your information is saved securely<span className="arrow-small">↗</span></div></section>
    {showForm && <section className="panel create-panel"><div className="panel-heading"><div><span className="eyebrow">NEW CLAIM</span><h2>Tell us about the incident</h2></div><button className="icon-button" onClick={() => setShowForm(false)} aria-label="Close">×</button></div><p className="panel-description">Your details are saved to your account. You can add supporting photos in the next step.</p>
      <form onSubmit={createClaim} className="claim-form">
        {policies.length > 0 ? <label className="wide">Which insured vehicle is involved?<select required value={selectedPolicyId} onChange={event => selectPolicy(event.target.value)}><option value="">Select an insured vehicle</option>{policies.map(policy => <option key={policy.id} value={policy.id}>{policy.vehicle_registration} · cover through {new Date(`${policy.effective_to}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}</option>)}</select><span className="field-hint">We’ll match the policy details from your account.</span></label> : <div className="wide policy-empty">{loadingPolicies ? 'Checking your active policy schedules…' : 'No active policy schedule matches this account. Ask your insurer or demo administrator to link a policy before starting a claim.'}</div>}
        {selectedPolicy && <div className="wide selected-policy"><span className="selected-policy-icon">✓</span><span><strong>Policy schedule found</strong><small>{selectedPolicy.vehicle_registration} · effective {new Date(`${selectedPolicy.effective_from}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })} to {new Date(`${selectedPolicy.effective_to}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}</small></span></div>}
        <label>Incident date<input type="date" required value={form.incident_date} onChange={e => setForm({ ...form, incident_date: e.target.value })} /></label>
        <label>Incident time<input type="time" required value={form.incident_time} onChange={e => setForm({ ...form, incident_time: e.target.value })} /></label>
        <label>Incident type<select value={form.incident_type} onChange={e => setForm({ ...form, incident_type: e.target.value as 'collision' | 'theft' })}><option value="collision">Collision</option><option value="theft">Theft</option></select></label>
        <label>Incident location<input required minLength={3} value={form.incident_location} onChange={e => setForm({ ...form, incident_location: e.target.value })} placeholder="City, area or landmark" /></label>
        <label>Driver name<input required minLength={2} value={form.driver_name} onChange={e => setForm({ ...form, driver_name: e.target.value })} placeholder="Full name" /></label>
        <label>Licence number <span className="optional">Optional</span><input value={form.driver_license_number} onChange={e => setForm({ ...form, driver_license_number: e.target.value })} placeholder="Driving licence number" /></label>
        <label className="wide">What happened?<textarea required minLength={20} maxLength={4000} value={form.incident_description} onChange={e => setForm({ ...form, incident_description: e.target.value })} placeholder="Describe the incident and any visible damage…" rows={4} /></label>
        <label className="check-row"><input type="checkbox" checked={form.third_party_involved} onChange={e => setForm({ ...form, third_party_involved: e.target.checked, police_report_required: e.target.checked || form.police_report_required })} /><span>A third party was involved</span></label>
        <label className="check-row"><input type="checkbox" checked={form.police_report_required} onChange={e => setForm({ ...form, police_report_required: e.target.checked })} /><span>A police report is required</span></label>
        {form.third_party_involved && <label className="wide">Third-party contact details<input value={form.third_party_contact} onChange={e => setForm({ ...form, third_party_contact: e.target.value })} placeholder="Name or contact information" /></label>}
        <div className="form-actions wide"><button className="button secondary" type="button" onClick={() => setShowForm(false)}>Cancel</button><button className="button primary" disabled={busy || !selectedPolicy}>{busy ? 'Saving…' : 'Save and continue'} <span>→</span></button></div>
      </form>
    </section>}
    <section className="section-title"><div><h2>Recent claims</h2><span>{claims.length} {claims.length === 1 ? 'claim' : 'claims'}</span></div></section>
    {claims.length ? <div className="claim-list">{claims.map(claim => <ClaimRow key={claim.id} claim={claim} onClick={() => onOpen(claim)} />)}</div>
      : <div className="empty-state"><span className="empty-icon">▧</span><h3>No claims yet</h3><p>When you start a claim, it will appear here so you can follow its progress.</p><button className="button secondary" onClick={() => setShowForm(true)}>Start your first claim <span>→</span></button></div>}
  </>
}

function StaffHome({ session, claims, onOpen, onRetry }: { session: Session; claims: Claim[]; onOpen: (claim: Claim) => void; onRetry: () => void }) {
  const reviewCount = claims.filter(claim => claim.status === 'pending_review').length
  return <>
    <section className="page-heading"><div><span className="eyebrow">{session.role === 'supervisor' ? 'SUPERVISOR WORKSPACE' : 'ADJUSTER WORKSPACE'}</span><h1>{session.role === 'supervisor' ? 'Review overview' : 'Assigned claims'}</h1><p>{session.role === 'supervisor' ? 'Review assessments and record a reasoned decision.' : 'Review evidence, document visible damage and prepare an assessment.'}</p></div><button className="button secondary" onClick={onRetry}>↻ Refresh</button></section>
    <section className="stat-row"><div className="stat-card"><span className="stat-icon green">▤</span><div><strong>{claims.length}</strong><span>{session.role === 'supervisor' ? 'In your scope' : 'Assigned to you'}</span></div></div><div className="stat-card"><span className="stat-icon amber">◷</span><div><strong>{reviewCount}</strong><span>Awaiting review</span></div></div></section>
    <section className="section-title"><div><h2>{session.role === 'supervisor' ? 'Claims in your insurer scope' : 'Your queue'}</h2><span>{claims.length} {claims.length === 1 ? 'claim' : 'claims'}</span></div></section>
    {claims.length ? <div className="claim-list">{claims.map(claim => <ClaimRow key={claim.id} claim={claim} onClick={() => onOpen(claim)} />)}</div>
      : <div className="empty-state"><span className="empty-icon">▤</span><h3>Your queue is clear</h3><p>Claims assigned to your account will appear here.</p><button className="button secondary" onClick={onRetry}>Refresh queue ↻</button></div>}
  </>
}

function ClaimRow({ claim, onClick }: { claim: Claim; onClick: () => void }) {
  return <button className="claim-row" onClick={onClick}><span className="claim-symbol">{claim.incident_type === 'theft' ? '⌕' : '↗'}</span><span className="claim-main"><strong>{claim.vehicle_registration}</strong><small>{claim.incident_type === 'theft' ? 'Theft' : 'Collision'} · {new Date(`${claim.incident_date}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}</small></span><span className="claim-policy">{claim.policy_number}</span><span className={`badge ${statusClass(claim.status)}`}><i />{statusLabels[claim.status] ?? claim.status.replaceAll('_', ' ')}</span><span className="row-arrow">→</span></button>
}

function ClaimDetail({ claim: initialClaim, session, onBack, onDeleted, onChange, onError }: { claim: Claim; session: Session; onBack: () => void; onDeleted: (message: string) => Promise<void>; onChange: (message: string) => Promise<void>; onError: (message: string) => void }) {
  const [claim, setClaim] = useState(initialClaim); const [evidence, setEvidence] = useState<Evidence[]>([])
  const [evidenceRequests, setEvidenceRequests] = useState<EvidenceRequest[]>([])
  const [adjusters, setAdjusters] = useState<{ id: string; full_name: string; email: string }[]>([])
  const [chosenAdjuster, setChosenAdjuster] = useState(''); const [assignmentReason, setAssignmentReason] = useState('')
  const [assessments, setAssessments] = useState<Assessment[]>([]); const [previews, setPreviews] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false); const [uploading, setUploading] = useState(false)
  const [category, setCategory] = useState('front_or_overall'); const [repairItems, setRepairItems] = useState<{ item_code: string; quantity: number; evidence_id: string }[]>([])
  const [jobs, setJobs] = useState<Record<string, { kind?: string; status: string; result?: Record<string, any>; error_code?: string }>>({})
  const [decision, setDecision] = useState('approve_for_progression'); const [rationale, setRationale] = useState('')
  const [checklist, setChecklist] = useState(''); const [activeTab, setActiveTab] = useState('overview')
  const isClaimant = session.role === 'claimant'; const canAssess = session.role === 'adjuster'
  const canManageEvidence = isClaimant && ['draft', 'pending_information', 'returned_for_information'].includes(claim.status)
  const openEvidenceRequests = evidenceRequests.filter(request => request.status === 'open')
  const canSubmitClaim = ['draft', 'pending_information', 'returned_for_information'].includes(claim.status)

  const loadDetail = useCallback(async () => {
    const [fresh, files, history, requests] = await Promise.all([
      api<Claim>(`/claims/${initialClaim.id}`), api<Evidence[]>(`/claims/${initialClaim.id}/evidence`),
      api<Assessment[]>(`/claims/${initialClaim.id}/assessments`), api<EvidenceRequest[]>(`/claims/${initialClaim.id}/evidence-requests`),
    ])
    setClaim(fresh); setEvidence(files); setAssessments(history); setEvidenceRequests(requests)
    const images = files.filter(file => file.content_type.startsWith('image/'))
    const blobEntries = await Promise.all(images.map(async file => {
      const response = await fetch(`/api/v1/claims/${fresh.id}/evidence/${file.id}/download`, { credentials: 'include' })
      if (!response.ok) return [file.id, ''] as const
      return [file.id, URL.createObjectURL(await response.blob())] as const
    }))
    setPreviews(current => { Object.values(current).forEach(url => URL.revokeObjectURL(url)); return Object.fromEntries(blobEntries.filter(([, url]) => url)) })
  }, [initialClaim.id])

  useEffect(() => {
    const timer = window.setTimeout(() => { loadDetail().catch(error => onError(errorText(error))) }, 0)
    return () => window.clearTimeout(timer)
  }, [loadDetail, onError])
  useEffect(() => {
    if (session.role !== 'supervisor') return
    api<{ id: string; full_name: string; email: string }[]>('/claims/adjusters')
      .then(items => { setAdjusters(items); setChosenAdjuster(current => current || items[0]?.id || '') })
      .catch(error => onError(errorText(error)))
  }, [session.role, onError])
  useEffect(() => () => Object.values(previews).forEach(url => URL.revokeObjectURL(url)), [previews])

  const pollJob = useCallback(async (jobId: string) => {
    for (let attempt = 0; attempt < 120; attempt += 1) {
      const result = await api<{ id: string; kind: string; status: string; result?: Record<string, any>; error_code?: string }>(`/claims/jobs/${jobId}`)
      setJobs(current => ({ ...current, [jobId]: result }))
      if (['succeeded', 'failed'].includes(result.status)) { await loadDetail(); return }
      await new Promise(resolve => window.setTimeout(resolve, 1500))
    }
    throw new Error('This job is taking longer than expected. Refresh the claim to check its status.')
  }, [loadDetail])

  async function uploadFiles(files: FileList | null) {
    if (!files?.length) return
    setUploading(true); onError('')
    try {
      for (const file of Array.from(files)) {
        const body = new FormData(); body.append('upload', file); body.append('category', category)
        const item = await api<Evidence>(`/claims/${claim.id}/evidence`, { method: 'POST', headers: { 'Idempotency-Key': idempotencyKey() }, body })
        setEvidence(current => [...current, item])
        if (item.content_type.startsWith('image/')) {
          const response = await fetch(`/api/v1/claims/${claim.id}/evidence/${item.id}/download`, { credentials: 'include' })
          if (response.ok) {
            const previewUrl = URL.createObjectURL(await response.blob())
            setPreviews(current => ({ ...current, [item.id]: previewUrl }))
          }
        }
      }
      await loadDetail(); await onChange('Photo evidence uploaded and saved to your claim.')
    } catch (error) { onError(errorText(error)) } finally { setUploading(false) }
  }

  async function submitClaim() {
    setBusy(true); onError('')
    try {
      let current = await api<Claim>(`/claims/${claim.id}`)
      const currentRequests = await api<EvidenceRequest[]>(`/claims/${claim.id}/evidence-requests`)
      setEvidenceRequests(currentRequests)
      for (const request of currentRequests.filter(item => item.status === 'open')) {
        await api(`/claims/${claim.id}/responses/${request.id}`, {
          method: 'POST', headers: { 'Idempotency-Key': idempotencyKey() },
          body: JSON.stringify({ expected_revision: current.revision, response_text: 'I have provided the requested claim information and supporting evidence.' }),
        })
        current = await api<Claim>(`/claims/${claim.id}`)
      }
      const updated = await api<Claim>(`/claims/${claim.id}/submit`, { method: 'POST', headers: { 'Idempotency-Key': idempotencyKey() }, body: JSON.stringify({ expected_revision: current.revision }) })
      setClaim(updated)
      await loadDetail()
      await onChange(updated.status === 'pending_information' ? 'The claim still needs information. Review the updated checklist below.' : 'Claim submitted. Its status will update as it moves through review.')
    } catch (error) { onError(errorText(error)) } finally { setBusy(false) }
  }

  async function removeEvidence(item: Evidence) {
    if (!window.confirm(`Remove ${item.original_name} from this claim? This cannot be undone.`)) return
    setBusy(true); onError('')
    try {
      await api<void>(`/claims/${claim.id}/evidence/${item.id}`, {
        method: 'DELETE', headers: { 'Idempotency-Key': idempotencyKey() },
        body: JSON.stringify({ expected_revision: claim.revision }),
      })
      await loadDetail()
      await onChange('Evidence removed from this claim.')
    } catch (error) { onError(errorText(error)) } finally { setBusy(false) }
  }

  async function deleteDraft() {
    if (!window.confirm('Permanently delete this unsubmitted draft and its uploaded files? This cannot be undone.')) return
    setBusy(true); onError('')
    try {
      await api<void>(`/claims/${claim.id}`, {
        method: 'DELETE', headers: { 'Idempotency-Key': idempotencyKey() },
        body: JSON.stringify({ expected_revision: claim.revision }),
      })
      await onDeleted('Draft claim and its uploaded files were deleted.')
    } catch (error) { onError(errorText(error)) } finally { setBusy(false) }
  }

  async function assignClaim() {
    if (!chosenAdjuster || assignmentReason.trim().length < 3) { onError('Choose an adjuster and enter a reason for the assignment.'); return }
    setBusy(true); onError('')
    try {
      await api(`/claims/${claim.id}/assign`, { method: 'POST', headers: { 'Idempotency-Key': idempotencyKey() }, body: JSON.stringify({ adjuster_id: chosenAdjuster, expected_revision: claim.revision, reason: assignmentReason.trim() }) })
      await loadDetail(); await onChange('Claim assignment saved. The adjuster can now access this claim.')
    } catch (error) { onError(errorText(error)) } finally { setBusy(false) }
  }

  async function analyzeImage(item: Evidence) {
    setBusy(true); onError('')
    try {
      const job = await api<{ id: string; kind: string; status: string }>(`/claims/${claim.id}/evidence/${item.id}/observations`, { method: 'POST', headers: { 'Idempotency-Key': idempotencyKey() }, body: JSON.stringify({ evidence_id: item.id }) })
      setJobs(current => ({ ...current, [job.id]: job })); await pollJob(job.id)
    } catch (error) { onError(errorText(error)) } finally { setBusy(false) }
  }

  async function runAssessment() {
    if (!repairItems.length) { onError('Add a repair item and link it to an uploaded photo before assessing.'); return }
    setBusy(true); onError('')
    try {
      const job = await api<{ id: string; kind: string; status: string }>(`/claims/${claim.id}/assessment-jobs`, {
        method: 'POST', headers: { 'Idempotency-Key': idempotencyKey() },
        body: JSON.stringify({ expected_revision: claim.revision, verified_facts: [], repair_items: repairItems.map(item => ({ item_code: item.item_code, quantity: item.quantity, evidence_ids: [item.evidence_id] })) }),
      })
      setJobs(current => ({ ...current, [job.id]: job })); await pollJob(job.id)
    } catch (error) { onError(errorText(error)) } finally { setBusy(false) }
  }

  async function submitDecision(event: FormEvent) {
    event.preventDefault(); setBusy(true); onError('')
    try {
      const payload: Record<string, unknown> = { expected_revision: claim.revision, assessment_id: assessments[0]?.id, decision, rationale }
      if (decision === 'return_for_information') payload.information_checklist = checklist
      await api(`/claims/${claim.id}/review-decisions`, { method: 'POST', headers: { 'Idempotency-Key': idempotencyKey() }, body: JSON.stringify(payload) })
      await loadDetail(); await onChange('Supervisor decision saved. The claimant will see the updated status.')
    } catch (error) { onError(errorText(error)) } finally { setBusy(false) }
  }

  return <>
    <button className="back-link" onClick={onBack}>← <span>All claims</span></button>
    <section className="detail-heading"><div><div className="detail-title-row"><span className="claim-symbol large">{claim.incident_type === 'theft' ? '⌕' : '↗'}</span><div><span className="eyebrow">CLAIM {claim.id.slice(0, 8).toUpperCase()}</span><h1>{claim.vehicle_registration}</h1></div></div><p>{claim.incident_type === 'theft' ? 'Theft' : 'Collision'} · {claim.policy_number} · Incident {new Date(`${claim.incident_date}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'long', year: 'numeric' })}</p></div><div className="detail-actions">{isClaimant && claim.status === 'draft' && <button className="button danger secondary" onClick={deleteDraft} disabled={busy}>Delete draft</button>}<span className={`badge prominent ${statusClass(claim.status)}`}><i />{statusLabels[claim.status] ?? claim.status}</span></div></section>
    <nav className="tabs">{['overview', 'evidence', 'assessment'].map(tab => <button key={tab} className={activeTab === tab ? 'active' : ''} onClick={() => setActiveTab(tab)}>{tab === 'overview' ? 'Overview' : tab === 'evidence' ? `Evidence (${evidence.length})` : 'Assessment'}{tab === 'assessment' && assessments.length > 0 && <span className="tab-count">{assessments.length}</span>}</button>)}</nav>
    {activeTab === 'overview' && <div className="detail-grid">
      <section className="panel"><div className="panel-heading"><div><span className="eyebrow">CLAIM DETAILS</span><h2>Incident information</h2></div><span className="small-tag">Revision {claim.revision}</span></div><dl className="detail-list"><div><dt>Date & time</dt><dd>{claim.incident_date} at {claim.incident_time}</dd></div><div><dt>Location</dt><dd>{claim.incident_location}</dd></div><div><dt>Driver</dt><dd>{claim.driver_name}</dd></div><div><dt>Third party involved</dt><dd>{claim.third_party_involved ? 'Yes' : 'No'}</dd></div><div className="description"><dt>What happened</dt><dd>{claim.incident_description}</dd></div></dl>{claim.review_flags?.length > 0 && <div className="notice-box"><strong>Items to review</strong><ul>{claim.review_flags.map(flag => <li key={flag}>{flag.replaceAll('_', ' ')}</li>)}</ul></div>}</section>
      <section className="panel status-panel"><div className="panel-heading"><div><span className="eyebrow">CLAIM JOURNEY</span><h2>What happens next</h2></div></div><StatusJourney status={claim.status} />{isClaimant && openEvidenceRequests.length > 0 && <InformationChecklist requests={openEvidenceRequests} evidence={evidence} />}<p className="journey-note">{isClaimant ? 'Your claim is stored securely. You can return here at any time to see updates.' : 'Claim progression and final decisions are made by an authorized human reviewer.'}</p>{isClaimant && canSubmitClaim && <button className="button primary full" onClick={() => setActiveTab('evidence')}>{claim.status === 'draft' ? 'Add photos and submit →' : 'Provide requested information →'}</button>}</section>
      {session.role === 'supervisor' && claim.status !== 'closed' && <section className="panel assignment-panel"><div className="panel-heading"><div><span className="eyebrow">WORK ALLOCATION</span><h2>{claim.assigned_adjuster_id ? 'Reassign claim' : 'Assign an adjuster'}</h2><p className="panel-description">Only an adjuster in your insurer scope can be assigned.</p></div></div><div className="assignment-form"><label>Adjuster<select value={chosenAdjuster} onChange={event => setChosenAdjuster(event.target.value)}><option value="">Select an adjuster</option>{adjusters.map(adjuster => <option key={adjuster.id} value={adjuster.id}>{adjuster.full_name} · {adjuster.email}</option>)}</select></label><label>Reason<input value={assignmentReason} onChange={event => setAssignmentReason(event.target.value)} placeholder="Reason for assignment" /></label><button className="button primary" disabled={busy || !chosenAdjuster || assignmentReason.trim().length < 3} onClick={assignClaim}>{busy ? 'Saving…' : 'Save assignment →'}</button></div></section>}
    </div>}
    {activeTab === 'evidence' && <div className="panel evidence-panel"><div className="panel-heading"><div><span className="eyebrow">SUPPORTING DOCUMENTS</span><h2>Claim evidence</h2><p className="panel-description">Photos and documents are kept private and linked to this claim.</p></div><span className="small-tag">{evidence.length} file{evidence.length === 1 ? '' : 's'}</span></div>
      {isClaimant && ['draft', 'pending_information', 'returned_for_information'].includes(claim.status) && <div className="upload-area"><label className="upload-select">File category<select value={category} onChange={event => setCategory(event.target.value)}><option value="front_or_overall">Vehicle overview photo</option><option value="damage_closeup">Damage close-up photo</option><option value="side_or_opposite">Side / opposite view photo</option><option value="ownership_or_registration">Registration / ownership</option><option value="policy_schedule">Policy schedule</option><option value="police_report">Police report</option><option value="other">Other supporting file</option></select></label><label className="upload-drop"><input type="file" accept="image/jpeg,image/png,application/pdf" multiple onChange={event => uploadFiles(event.target.files)} disabled={uploading} /><span className="upload-plus">＋</span><strong>{uploading ? 'Uploading securely…' : 'Choose files or drop them here'}</strong><small>JPEG, PNG or PDF · Up to 12 MB per file</small></label></div>}
      {isClaimant && openEvidenceRequests.length > 0 && <InformationChecklist requests={openEvidenceRequests} evidence={evidence} />}
      {evidence.length ? <div className="evidence-grid">{evidence.map(item => <article className="evidence-card" key={item.id}><div className="evidence-preview">{previews[item.id] ? <img src={previews[item.id]} alt={`Uploaded evidence: ${item.original_name}`} /> : <span className="file-icon">▤</span>}</div><div className="evidence-info"><strong title={item.original_name}>{item.original_name}</strong><small>{item.category.replaceAll('_', ' ')} · {formatFileSize(item.size_bytes)}</small></div>{canManageEvidence && <button className="remove-evidence" onClick={() => removeEvidence(item)} disabled={busy}>Remove file</button>}{canAssess && item.content_type.startsWith('image/') && photoCategories.has(item.category) && <button className="button secondary mini" onClick={() => analyzeImage(item)} disabled={busy}>Analyze photo ↗</button>}</article>)}</div>
        : <div className="empty-inline"><span>▧</span><p>No evidence uploaded yet.</p></div>}
      {isClaimant && canSubmitClaim && <div className="submit-bar"><div><strong>{claim.status === 'draft' ? 'Ready to send your claim?' : 'Ready to send the requested information?'}</strong><small>{openEvidenceRequests.length ? 'We’ll mark the request as answered and validate your updated evidence.' : 'The backend will check the updated claim before it moves forward.'}</small></div><button className="button primary" onClick={submitClaim} disabled={busy || !evidence.length}>{busy ? claim.status === 'draft' ? 'Submitting…' : 'Resubmitting…' : claim.status === 'draft' ? 'Submit claim' : 'Resubmit claim'} <span>→</span></button></div>}
    </div>}
    {activeTab === 'assessment' && <AssessmentPanel claim={claim} session={session} assessments={assessments} evidence={evidence} repairItems={repairItems} setRepairItems={setRepairItems} jobs={jobs} busy={busy} onAssess={runAssessment} decision={decision} setDecision={setDecision} rationale={rationale} setRationale={setRationale} checklist={checklist} setChecklist={setChecklist} onDecision={submitDecision} />}
  </>
}

function InformationChecklist({ requests, evidence }: { requests: EvidenceRequest[]; evidence: Evidence[] }) {
  const items = [...new Set(requests.flatMap(request => request.checklist.split(';').map(item => item.trim()).filter(Boolean)))]
  const categories: Record<string, string> = { front_or_overall: 'Overview', damage_closeup: 'Damage close-up', side_or_opposite: 'Side / opposite' }
  const suppliedViews = evidence.filter(item => item.content_type.startsWith('image/') && categories[item.category])
  const uniquePhotoCount = new Set(suppliedViews.map(item => item.sha256)).size
  const duplicatePhotoCount = suppliedViews.length - uniquePhotoCount
  const viewCounts = Object.entries(categories).map(([category, label]) => ({ label, count: new Set(suppliedViews.filter(item => item.category === category).map(item => item.sha256)).size }))
  return <section className="information-checklist"><div className="request-heading"><span>!</span><div><strong>Why information is needed</strong><small>The claim can’t move to assessment until these items are provided.</small></div></div><ul>{items.map(item => <li key={item}>{item}</li>)}</ul>{viewCounts.some(view => view.count > 0) && <div className="photo-view-counts"><strong>Photo views on file</strong>{viewCounts.map(view => <span key={view.label} className={view.count > 0 ? 'supplied' : 'missing'}>{view.label}<b>{view.count}</b></span>)}</div>}<div className="distinct-photo-summary"><strong>Distinct exterior photos</strong><span>{uniquePhotoCount} of 3 required</span></div>{duplicatePhotoCount > 0 && <p className="duplicate-photo-warning">{duplicatePhotoCount} upload{duplicatePhotoCount === 1 ? '' : 's'} match an existing photo and don’t count as a different view. Upload different angles of the vehicle.</p>}</section>
}

function StatusJourney({ status }: { status: string }) {
  const stages = ['submitted', 'under_assessment', 'pending_review', 'approved_for_progression']
  const current = stages.indexOf(status)
  return <div className="journey">{stages.map((stage, index) => <div className={`journey-step ${index <= current ? 'done' : ''} ${index === current ? 'current' : ''}`} key={stage}><span className="journey-marker">{index < current ? '✓' : index + 1}</span><div><strong>{stage === 'pending_review' ? 'Human review' : statusLabels[stage]}</strong><small>{index === 0 ? 'Claim sent to the insurer' : index === 1 ? 'Evidence and details assessed' : index === 2 ? 'Supervisor reviews the assessment' : 'Progression decision recorded'}</small></div></div>)}{['pending_information', 'returned_for_information', 'escalated', 'closed'].includes(status) && <div className={`journey-exception ${statusClass(status)}`}><strong>{statusLabels[status]}</strong><span>{status === 'pending_information' || status === 'returned_for_information' ? 'Please provide the requested information to continue.' : status === 'escalated' ? 'The claim needs additional human review.' : 'This claim has been closed.'}</span></div>}</div>
}

function AssessmentPanel({ claim, session, assessments, evidence, repairItems, setRepairItems, jobs, busy, onAssess, decision, setDecision, rationale, setRationale, checklist, setChecklist, onDecision }: {
  claim: Claim; session: Session; assessments: Assessment[]; evidence: Evidence[];
  repairItems: { item_code: string; quantity: number; evidence_id: string }[];
  setRepairItems: (items: { item_code: string; quantity: number; evidence_id: string }[]) => void;
  jobs: Record<string, { kind?: string; status: string; result?: Record<string, any>; error_code?: string }>;
  busy: boolean; onAssess: () => void; decision: string; setDecision: (value: string) => void;
  rationale: string; setRationale: (value: string) => void; checklist: string; setChecklist: (value: string) => void;
  onDecision: (event: FormEvent) => void;
}) {
  const latest = assessments[0]; const result = latest?.result ?? {}; const estimate = result.estimate ?? {}
  const imageFiles = evidence.filter(item => item.content_type.startsWith('image/'))
  const citations = result.citations ?? result.narrative?.citations ?? []
  const savedObservations = collectObservations(result.visual_observations ?? [])
  const liveObservations = collectObservations(Object.values(jobs).flatMap(job => {
    if (Array.isArray(job.result?.visual_observations)) return job.result.visual_observations
    const photoResult = job.result?.observations
    return photoResult?.observations ? [{ evidence_id: photoResult.observations[0]?.image_id, observations: photoResult }] : []
  }))
  const observations = savedObservations.length ? savedObservations : liveObservations
  const visibleJobs = Object.entries(jobs).filter(([, job]) => job.status !== 'succeeded')
  const grossValue = estimate.gross_estimate ?? estimate.parts_and_labour_subtotal
  const grossLabel = estimate.gross_estimate != null ? 'Gross repair estimate' : 'Known repairs subtotal'
  const canReview = session.role === 'supervisor' && claim.status === 'pending_review' && latest
  return <div className="assessment-layout">
    {session.role === 'adjuster' && claim.status === 'under_assessment' && <section className="panel repair-panel"><div className="panel-heading"><div><span className="eyebrow">ASSESSOR WORKSPACE</span><h2>Confirm visible repair items</h2><p className="panel-description">Only add supported visible damage. Each line must cite a photo from this claim.</p></div></div>
      <div className="repair-rows">{repairItems.map((item, index) => <div className="repair-row" key={`${item.item_code}-${index}`}><label>Repair item<select value={item.item_code} onChange={event => setRepairItems(repairItems.map((line, row) => row === index ? { ...line, item_code: event.target.value } : line))}>{rates.map(rate => <option key={rate.code} value={rate.code}>{rate.label}</option>)}</select></label><label>Quantity<input type="number" min="0.01" step="0.01" value={item.quantity} onChange={event => setRepairItems(repairItems.map((line, row) => row === index ? { ...line, quantity: Number(event.target.value) } : line))} /></label><label>Photo evidence<select value={item.evidence_id} onChange={event => setRepairItems(repairItems.map((line, row) => row === index ? { ...line, evidence_id: event.target.value } : line))}>{imageFiles.map(file => <option key={file.id} value={file.id}>{file.original_name}</option>)}</select></label><button className="remove-line" onClick={() => setRepairItems(repairItems.filter((_, row) => row !== index))} aria-label="Remove repair item">×</button></div>)}</div>
      <div className="repair-actions"><button className="text-button" onClick={() => imageFiles.length && setRepairItems([...repairItems, { item_code: 'BUMP-F', quantity: 1, evidence_id: imageFiles[0].id }])} disabled={!imageFiles.length}>＋ Add repair item</button><button className="button primary" onClick={onAssess} disabled={busy || !repairItems.length}>{busy ? <><span className="spinner" /> Preparing assessment…</> : 'Run cited assessment →'}</button></div>
      {!imageFiles.length && <p className="subtle-warning">No claim photos are available yet. Ask the claimant to upload readable photos before assessing.</p>}
    </section>}
    {visibleJobs.map(([id, job]) => <section className={`job-status ${job.status === 'failed' ? 'failed' : ''}`} key={id}><span className="job-icon">{job.status === 'failed' ? '!' : <span className="spinner" />}</span><div><strong>{job.status === 'failed' ? 'Analysis could not be completed' : job.kind === 'image_observation' ? 'Reviewing photo evidence…' : 'Preparing assessment…'}</strong><small>{job.status === 'failed' ? `No result was generated (${job.error_code ?? 'unknown error'}). Retry when the service is available.` : 'This may take a short while. Keep this page open.'}</small></div></section>)}
    {observations.length > 0 && <section className="panel observation-panel"><div className="panel-heading"><div><span className="eyebrow">PHOTO REVIEW</span><h2>Visible damage observations</h2><p className="panel-description">Visual observations are linked to uploaded photos. Hidden damage is not assessed.</p></div><span className="small-tag">{observations.length} observation{observations.length === 1 ? '' : 's'}</span></div><div className="observation-list">{observations.map((observation, index) => {
      const image = evidence.find(item => item.id === observation.evidence_id)
      const uncertainty = typeof observation.uncertainty === 'string' && !['', 'none', 'n/a'].includes(observation.uncertainty.trim().toLowerCase()) ? observation.uncertainty : ''
      return <article className="observation-card" key={`${observation.evidence_id}-${observation.component}-${index}`}><div className="observation-heading"><div><strong>{observation.component || 'Visible damage'}</strong><span>{observation.damage_type || 'Observation'}</span></div><span className={`severity ${String(observation.severity || 'unclear').toLowerCase()}`}>{observation.severity || 'Unclear'}</span></div><p>{observation.visible_evidence || 'No visible evidence description was returned.'}</p><div className="observation-foot"><span>Photo: {image?.original_name ?? 'Claim image'}</span>{uncertainty && <span>Uncertainty: {uncertainty}</span>}</div></article>
    })}</div></section>}
    {latest ? <>
      <section className="panel estimate-panel"><div className="panel-heading"><div><span className="eyebrow">ASSESSMENT · VERSION {latest.version}</span><h2>Assessment summary</h2></div><span className="small-tag">{latest.claim_revision === claim.revision ? 'Current' : 'May be out of date'}</span></div>
        <div className="estimate-summary"><div className="estimate-primary"><span>Indicative net estimate</span><strong>{money(estimate.indicative_net)}</strong><small>{estimate.indicative_net == null ? result.review_flags?.includes('prior_paid_claims_unknown') ? 'Unknown until prior paid claim history is verified.' : 'Not calculable from the current verified information.' : 'Indicative only · not a settlement offer'}</small></div><div className="estimate-stats"><div><span>{grossLabel}</span><strong>{money(grossValue)}</strong></div><div><span>Applicable excess</span><strong>{money(estimate.total_excess_applied_once ?? result.deductible?.total_excess)}</strong></div><div><span>Remaining cover</span><strong>{money(estimate.remaining_limit ?? result.remaining_limit)}</strong></div></div></div>
        {estimate.lines?.length > 0 && <div className="repair-breakdown"><h3>Confirmed repair items</h3>{estimate.lines.map((line: Record<string, any>, index: number) => <div className="repair-breakdown-row" key={`${line.item_code}-${index}`}><span><strong>{line.item_code}</strong><small>Quantity {line.quantity}</small></span><span>{line.status === 'priced' ? money(line.amount) : 'Amount unknown'}</span></div>)}</div>}
        {result.rule_results && <div className="finding-list"><h3>Coverage findings</h3>{result.rule_results.map((rule: Record<string, any>, index: number) => <div className="finding" key={index}><span className={`finding-mark ${rule.outcome}`}>{rule.outcome === 'covered' ? '✓' : rule.outcome === 'excluded' ? '!' : '?'}</span><div><strong>{String(rule.rule_id ?? 'Coverage review').replaceAll('_', ' ')}</strong><p>{rule.explanation ?? 'A human reviewer should consider this finding.'}</p>{rule.missing_facts?.length > 0 && <small>Needs verification: {rule.missing_facts.join(', ').replaceAll('_', ' ')}</small>}</div><span className="finding-state">{rule.outcome ?? 'unclear'}</span></div>)}</div>}
        {result.review_flags?.length > 0 && <div className="notice-box"><strong>Review flags</strong><ul>{result.review_flags.map((flag: string) => <li key={flag}>{flag.replaceAll('_', ' ')}</li>)}</ul></div>}
        {result.completeness?.missing?.length > 0 && <div className="notice-box amber"><strong>More information needed</strong><ul>{result.completeness.missing.map((item: string) => <li key={item}>{item}</li>)}</ul></div>}
      </section>
      <section className="panel"><div className="panel-heading"><div><span className="eyebrow">POLICY SUPPORT</span><h2>Sources & citations</h2></div></div>{citations.length ? citations.map((citation: Record<string, any>, index: number) => <article className="citation" key={index}><div className="citation-top"><strong>{citation.section ?? citation.section_title ?? 'Policy reference'}</strong><span>Page {citation.page_number ?? citation.page ?? '—'}</span></div><p>{citation.excerpt ?? citation.text ?? 'Policy excerpt'}</p><small>{citation.version ? `Policy version ${citation.version}` : citation.policy_version ? `Policy version ${citation.policy_version}` : 'Synthetic motor policy'}</small></article>) : <p className="empty-copy">Policy citations will appear here when included in the saved assessment. The rule-based findings remain separate from the human review decision.</p>}</section>
      {result.narrative?.plain_language_summary && <section className="panel narrative-panel"><span className="eyebrow">ASSESSMENT NOTES</span><p>{result.narrative.plain_language_summary}</p></section>}
    </> : <section className="panel empty-assessment"><span className="empty-icon">▤</span><h2>No assessment yet</h2><p>{session.role === 'claimant' ? 'An authorized adjuster will assess the submitted evidence. Once saved, the assessment and indicative estimate will be available here.' : 'The assessment and indicative estimate will appear here once an authorized adjuster completes it.'}</p></section>}
    {canReview && <section className="panel supervisor-panel"><div className="panel-heading"><div><span className="eyebrow">HUMAN REVIEW</span><h2>Record a review decision</h2><p className="panel-description">This is a progression decision, not payment authorization or claim settlement.</p></div></div><form className="review-form" onSubmit={onDecision}><label>Decision<select value={decision} onChange={event => setDecision(event.target.value)}><option value="approve_for_progression">Approve for progression</option><option value="return_for_information">Return for information</option><option value="escalate">Escalate for review</option><option value="close">Close claim</option></select></label><label>Rationale<textarea minLength={3} required value={rationale} onChange={event => setRationale(event.target.value)} rows={3} placeholder="Explain the reason for this decision" /></label>{decision === 'return_for_information' && <label>Information checklist<textarea minLength={3} required value={checklist} onChange={event => setChecklist(event.target.value)} rows={3} placeholder="What information is needed?" /></label>}<button className="button primary" disabled={busy || !rationale.trim()}>{busy ? 'Saving decision…' : 'Save human decision →'}</button></form></section>}
  </div>
}
