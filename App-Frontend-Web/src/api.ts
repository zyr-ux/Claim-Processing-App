export type Session = { id: string; email: string; full_name: string; role: string; csrf_token: string }
export type Claim = {
  id: string; policy_number: string; vehicle_registration: string; incident_date: string;
  incident_type: 'collision' | 'theft'; incident_time: string; incident_description: string;
  incident_location: string; driver_name: string; driver_license_number: string | null;
  third_party_involved: boolean; police_report_required: boolean; third_party_contact: string | null;
  status: string; revision: number; review_flags: string[]; assigned_adjuster_id: string | null;
}
export type Evidence = { id: string; claim_id: string; original_name: string; category: string; content_type: string; size_bytes: number; sha256: string }
export type ClaimPolicyOption = { id: string; policy_number: string; vehicle_registration: string; effective_from: string; effective_to: string; version: string }
export type EvidenceRequest = { id: string; claim_id: string; checklist: string; reason: string | null; response_text: string | null; status: string }
export type Assessment = { id: string; claim_id: string; version: number; claim_revision: number; result: Record<string, any> }

let csrfToken = ''
const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL?.trim() || '/api/v1').replace(/\/+$/, '')

export function apiFetch(path: string, options: RequestInit = {}) {
  return fetch(`${apiBaseUrl}${path}`, { ...options, credentials: 'include' })
}

export function setCsrf(token: string) { csrfToken = token }

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  if (csrfToken && options.method && options.method !== 'GET') headers.set('X-CSRF-Token', csrfToken)
  const response = await apiFetch(path, { ...options, headers })
  if (response.status === 204) return undefined as T
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    const message = body?.error?.message ?? body?.detail ?? (response.status === 401 ? 'Your session has expired. Please sign in again.' : 'The request could not be completed.')
    throw new Error(typeof message === 'string' ? message : 'The request could not be completed.')
  }
  return body as T
}

export const idempotencyKey = () => crypto.randomUUID()
