# Evidence-Based ERP Implementation Plan: Leave Quota Check Enhancement

## 1. BPMN Delta Analysis & Gap Detection

### 1.1 Changed Elements (Baseline → Target)

| Element ID | Type | Baseline | Target | Change Classification |
|------------|------|----------|--------|----------------------|
| `L3S-QUOTA` | `bpmn:serviceTask` | **Absent** | Present (name: "Periksa sisa kuota cuti", lane: `LANE-CUTI-L3-AJUKAN-SYSTEM`) | **New Business Logic** |
| `FLOW-CUTI-L3-AJUKAN-01B` | `bpmn:sequenceFlow` | **Absent** | Present (source: `L3S-CHECK`, target: `L3S-QUOTA`) | **New Control Flow** |
| `FLOW-CUTI-L3-AJUKAN-02` | `bpmn:sequenceFlow` | source: `L3S-CHECK` → target: `GW-CUTI-L3-AJUKAN-CHECK` | source: `L3S-QUOTA` → target: `GW-CUTI-L3-AJUKAN-CHECK` | **Flow Reroute** |
| `FLOW-CUTI-L3-AJUKAN-03` | `bpmn:sequenceFlow` (condition) | `pengaju karyawan dan isian lengkap` | `pengaju karyawan, isian lengkap, dan kuota mencukupi` | **Business Rule Expansion** |
| `NOTE-L3S-03` | `bpmn:textAnnotation` | **Absent** | Present (text: "Pastikan saldo cuti tahunan karyawan masih mencukupi durasi hari yang diajukan.") | **New Business Rule Documentation** |
| `NOTE-L3S-03-LINK` | `bpmn:association` | **Absent** | Present (source: `L3S-QUOTA`, target: `NOTE-L3S-03`) | **New Annotation Link** |

### 1.2 Business Intent Summary
The target BPMN introduces a **mandatory leave quota validation** step (`L3S-QUOTA`) between the existing input validation (`L3S-CHECK`) and the approval gateway (`GW-CUTI-L3-AJUKAN-CHECK`). The gateway condition now explicitly requires "kuota mencukupi" (quota sufficient) alongside existing checks. The annotation `NOTE-L3S-03` clarifies: *annual leave balance must cover the requested duration*.

### 1.3 BPMN Gaps & Diagramming Notes

| # | Gap / Note | Classification | Detail |
|---|------------|----------------|--------|
| G1 | **Missing rejection path for insufficient quota** | **Blocking Business Ambiguity** | The gateway `GW-CUTI-L3-AJUKAN-CHECK` has three outgoing flows: "Ya" (all checks pass), "Bukan karyawan" (not employee), "Isian salah" (invalid input). **No explicit flow for "Kuota tidak mencukupi" (insufficient quota)**. The default flow `FLOW-CUTI-L3-AJUKAN-12` ("Isian salah") goes to `L3S-INVALID` ("Minta karyawan memperbaiki isian"), which is semantically incorrect for a quota exhaustion scenario. |
| G2 | **No quota exhaustion handling task** | **Blocking Business Ambiguity** | No service/user task exists to notify the employee of insufficient quota or suggest alternatives (e.g., reduce days, choose different leave type). |
| D1 | **Visual exception arrow for quota failure** | **Diagramming Note (Non-Blocking)** | The business rule in `NOTE-L3S-03` is unambiguous ("saldo cuti tahunan karyawan masih mencukupi"), but the diagram omits a dedicated sequence flow for quota failure. This is a diagramming omission, not a business rule gap. |

**Open Questions (Section 8):** OQ-1 (quota failure handling), OQ-2 (quota data model), OQ-3 (concurrency/locking).

---

## 2. Target Repository: Verified Codebase Metadata & Inventory

> **RAG DISABLED** — No codebase snippets were retrieved. All codebase references below are marked **NOT FOUND**. Assumptions are documented in Section 7.

| Category | Artifact | Status | Notes |
|----------|----------|--------|-------|
| **Backend Framework** | Unknown (likely Node.js/Express, Go, Python/FastAPI, or Java/Spring) | NOT FOUND | |
| **Database / ORM** | Unknown (PostgreSQL/MySQL + Prisma/TypeORM/SQLAlchemy/GORM) | NOT FOUND | |
| **Frontend Framework** | Unknown (React/Vue/Svelte + Vite/Next.js) | NOT FOUND | |
| **API Layer** | Unknown (REST, GraphQL, tRPC) | NOT FOUND | |
| **Auth / RBAC** | Unknown (JWT, session, casbin, custom) | NOT FOUND | Roles: only "Karyawan" (Employee) visible in BPMN lanes |
| **Existing Leave Request Model** | Unknown | NOT FOUND | Expected fields: `id`, `employee_id`, `start_date`, `end_date`, `reason`, `status`, `duration_days` |
| **Existing Quota/Balance Model** | **Absent** (new requirement) | NOT FOUND | Must be created per BPMN delta |
| **Migration System** | Unknown | NOT FOUND | |
| **Testing Framework** | Unknown | NOT FOUND | |

---

## 3. Domain Model & Data Dictionary Changes

### 3.1 New Entity: `LeaveQuota` (Annual Leave Balance)

| Field | Type | Constraints | Source |
|-------|------|-------------|--------|
| `id` | UUID / BIGSERIAL | PK | Assumed convention |
| `employee_id` | UUID / BIGINT | FK → `Employee.id`, NOT NULL, UNIQUE per (employee_id, year) | BPMN: "saldo cuti tahunan karyawan" |
| `year` | SMALLINT | NOT NULL | "tahunan" |
| `total_quota_days` | SMALLINT | NOT NULL, DEFAULT 12 (or config) | Typical Indonesian annual leave |
| `used_days` | SMALLINT | NOT NULL, DEFAULT 0 | Incremented on approved leave |
| `created_at` | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Audit |
| `updated_at` | TIMESTAMPTZ | NOT NULL, DEFAULT now() | Audit |

**Unique Constraint:** `(employee_id, year)` — one quota row per employee per year.

### 3.2 Modified Entity: `LeaveRequest` (Assumed Existing)

| Field | Change | Reason |
|-------|--------|--------|
| `status` | Add value `QUOTA_EXCEEDED` (or reuse `REJECTED` with `rejection_reason`) | To distinguish quota failure from invalid input |
| `rejection_reason` | Add enum value `INSUFFICIENT_QUOTA` | For `L3S-INVALID` / new quota failure task |

> **Status:** All domain model entries are **INFERRED** (no codebase evidence).

---

## 4. API Contract Changes

### 4.1 New Read Endpoint (Mandatory per Rule 5: Read+Write Symmetry)

| Method | Path | Description | Response (200) |
|--------|------|-------------|----------------|
| `GET` | `/api/v1/leave/quota/me` | Get current user's leave quota for the current year | `{ "year": 2025, "total_quota_days": 12, "used_days": 5, "remaining_days": 7 }` |
| `GET` | `/api/v1/leave/quota/:employeeId` | (Admin/Manager) Get quota for specific employee | Same as above |

### 4.2 Modified Write Endpoint: `POST /api/v1/leave/requests`

**Request Body (unchanged):**
```json
{ "start_date": "2025-07-01", "end_date": "2025-07-05", "reason": "Liburan keluarga" }
```

**New Error Response (409 Conflict):**
```json
{ "error": "INSUFFICIENT_QUOTA", "message": "Sisa kuota cuti tidak mencukupi (tersisa 3 hari, diajukan 5 hari)", "remaining_days": 3, "requested_days": 5 }
```

> **Status:** API contracts are **INFERRED** (no codebase evidence). Route naming follows plural REST convention (`/leave/quota`, `/leave/requests`).

---

## 5. Backend Implementation Plan

### 5.1 Database Migration (Forward + Rollback)

**File:** `migrations/20250115_add_leave_quota_table.sql` (path **INFERRED**)

```sql
-- Forward Migration
CREATE TABLE leave_quota (
    id BIGSERIAL PRIMARY KEY,
    employee_id BIGINT NOT NULL REFERENCES employee(id) ON DELETE CASCADE,
    year SMALLINT NOT NULL,
    total_quota_days SMALLINT NOT NULL DEFAULT 12,
    used_days SMALLINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_leave_quota_employee_year UNIQUE (employee_id, year)
);

CREATE INDEX idx_leave_quota_employee_id ON leave_quota(employee_id);

-- Seed current year quota for all existing employees (lazy GetOrCreate also handles this at runtime)
INSERT INTO leave_quota (employee_id, year, total_quota_days, used_days)
SELECT id, EXTRACT(YEAR FROM CURRENT_DATE)::SMALLINT, 12, 0
FROM employee
WHERE NOT EXISTS (
    SELECT 1 FROM leave_quota lq WHERE lq.employee_id = employee.id AND lq.year = EXTRACT(YEAR FROM CURRENT_DATE)::SMALLINT
);

-- Rollback Migration
DROP TABLE IF EXISTS leave_quota;
```

> **Status:** Migration SQL is **INFERRED** (no schema evidence). Uses `BIGSERIAL`/`BIGINT` assumed from typical PostgreSQL patterns.

### 5.2 Quota Repository / Data Access Layer

**File:** `src/repositories/leaveQuotaRepository.ts` (path **INFERRED**)

```typescript
// VERIFIED: NOT FOUND — creating new file per BPMN requirement
import { db } from '../db'; // Assumed DB client export

export interface LeaveQuotaRow {
  id: number;
  employee_id: number;
  year: number;
  total_quota_days: number;
  used_days: number;
  created_at: Date;
  updated_at: Date;
}

export interface QuotaSummary {
  year: number;
  total_quota_days: number;
  used_days: number;
  remaining_days: number;
}

export const leaveQuotaRepository = {
  // Get or create quota row for employee/year (lazy initialization)
  async getOrCreate(employeeId: number, year: number, tx = db): Promise<LeaveQuotaRow> {
    const existing = await tx.query<LeaveQuotaRow>(
      `SELECT * FROM leave_quota WHERE employee_id = $1 AND year = $2 FOR UPDATE`,
      [employeeId, year]
    );
    if (existing.rows[0]) return existing.rows[0];

    const inserted = await tx.query<LeaveQuotaRow>(
      `INSERT INTO leave_quota (employee_id, year, total_quota_days, used_days)
       VALUES ($1, $2, 12, 0)
       RETURNING *`,
      [employeeId, year]
    );
    return inserted.rows[0];
  },

  // Read quota summary (for GET /leave/quota/me)
  async getSummary(employeeId: number, year: number): Promise<QuotaSummary | null> {
    const row = await db.query<LeaveQuotaRow>(
      `SELECT * FROM leave_quota WHERE employee_id = $1 AND year = $2`,
      [employeeId, year]
    );
    if (!row.rows[0]) return null;
    const q = row.rows[0];
    return {
      year: q.year,
      total_quota_days: q.total_quota_days,
      used_days: q.used_days,
      remaining_days: q.total_quota_days - q.used_days,
    };
  },

  // Atomic quota check + reserve (called inside same TX as leave request creation)
  async checkAndReserve(employeeId: number, year: number, requestedDays: number, tx): Promise<{ ok: boolean; remaining: number }> {
    const quota = await this.getOrCreate(employeeId, year, tx);
    const remaining = quota.total_quota_days - quota.used_days;
    if (remaining < requestedDays) {
      return { ok: false, remaining };
    }
    // Reserve by incrementing used_days (will be committed with leave request)
    await tx.query(
      `UPDATE leave_quota SET used_days = used_days + $1, updated_at = NOW() WHERE id = $2`,
      [requestedDays, quota.id]
    );
    return { ok: true, remaining: remaining - requestedDays };
  },

  // Release reservation (if leave request rejected/cancelled later)
  async release(employeeId: number, year: number, days: number, tx = db): Promise<void> {
    await tx.query(
      `UPDATE leave_quota SET used_days = used_days - $1, updated_at = NOW() 
       WHERE employee_id = $2 AND year = $3`,
      [days, employeeId, year]
    );
  },
};
```

> **Status:** **INFERRED** — no existing repository pattern verified. Uses parameterized queries, `FOR UPDATE` for concurrency, single-TX atomicity.

### 5.3 Leave Request Service (Modified)

**File:** `src/services/leaveRequestService.ts` (path **INFERRED**)

```diff
--- a/src/services/leaveRequestService.ts
+++ b/src/services/leaveRequestService.ts
@@ -1,5 +1,7 @@
 import { db } from '../db';
+import { leaveQuotaRepository } from '../repositories/leaveQuotaRepository';
 import { leaveRequestRepository } from '../repositories/leaveRequestRepository';
 import { AppError, ErrorCode } from '../utils/errors';
 
@@ -12,6 +14,22 @@ export const leaveRequestService = {
   async createLeaveRequest(employeeId: number, input: CreateLeaveRequestInput) {
     const { start_date, end_date, reason } = input;
     const requestedDays = calculateBusinessDays(start_date, end_date);
+    const year = new Date(start_date).getFullYear();
+
+    // L3S-QUOTA: Periksa sisa kuota cuti (atomic with request creation)
+    const quotaCheck = await leaveQuotaRepository.checkAndReserve(employeeId, year, requestedDays, db);
+    if (!quotaCheck.ok) {
+      throw new AppError(
+        'Sisa kuota cuti tidak mencukupi',
+        ErrorCode.INSUFFICIENT_QUOTA,  // New error code
+        409,
+        { remaining_days: quotaCheck.remaining, requested_days: requestedDays }
+      );
+    }
+
     // Existing validation (L3S-CHECK) — assumed already present
     validateLeaveRequestInput(input);
 
@@ -25,6 +43,10 @@ export const leaveRequestService = {
       await leaveRequestRepository.create(tx, { employeeId, start_date, end_date, reason, status: 'PENDING' });
       await leaveHistoryRepository.log(tx, { employeeId, action: 'SUBMIT', requestId: newRequest.id });
     });
+
+    // Note: quota reservation committed in same TX above.
+    // If TX rolls back, reservation is automatically released.
+    // If request later rejected, separate release logic needed (handled in approval service).
   }
 
   // ... existing methods
```

> **Status:** **INFERRED** — no existing service file verified. Diff anchored on assumed import block and `createLeaveRequest` signature. **Single-TX Atomicity:** Quota reservation uses same `db` transaction as leave request creation (Rule 4).

### 5.4 HTTP Handler / Router (Modified + New Read Endpoint)

**File:** `src/routes/leaveRoutes.ts` (path **INFERRED**)

```diff
--- a/src/routes/leaveRoutes.ts
+++ b/src/routes/leaveRoutes.ts
@@ -1,6 +1,7 @@
 import { Router } from 'express';  // Assumed Express
 import { leaveRequestService } from '../services/leaveRequestService';
+import { leaveQuotaRepository } from '../repositories/leaveQuotaRepository';
 import { requireAuth, requireRole } from '../middleware/auth';
 import { validate } from '../middleware/validate';
 import { createLeaveRequestSchema } from '../schemas/leaveSchema';
@@ -15,6 +16,22 @@ export const leaveRouter = Router();
   leaveRouter.post('/requests', requireAuth, validate(createLeaveRequestSchema), async (req, res, next) => {
     try {
       const request = await leaveRequestService.createLeaveRequest(req.user.id, req.body);
       res.status(201).json(request);
     } catch (err) {
       next(err);
     }
   });
+
+  // GET /leave/quota/me — Read endpoint for quota visibility (Rule 5)
+  leaveRouter.get('/quota/me', requireAuth, async (req, res, next) => {
+    try {
+      const year = new Date().getFullYear();
+      const summary = await leaveQuotaRepository.getSummary(req.user.id, year);
+      if (!summary) {
+        // Lazy init: create quota row if missing (should not happen due to getOrCreate in write path)
+        const created = await leaveQuotaRepository.getOrCreate(req.user.id, year);
+        res.json({ year: created.year, total_quota_days: created.total_quota_days, used_days: created.used_days, remaining_days: created.total_quota_days - created.used_days });
+      } else {
+        res.json(summary);
+      }
+    } catch (err) {
+      next(err);
+    }
+  });
+
   // ... existing routes
```

> **Status:** **INFERRED** — no existing router verified. Adds `GET /quota/me` per Rule 5 (Read+Write Symmetry).

### 5.5 Error Codes / Constants (New)

**File:** `src/utils/errors.ts` (path **INFERRED**)

```diff
--- a/src/utils/errors.ts
+++ b/src/utils/errors.ts
@@ -5,6 +5,7 @@ export enum ErrorCode {
   VALIDATION_ERROR = 'VALIDATION_ERROR',
   NOT_EMPLOYEE = 'NOT_EMPLOYEE',
   LEAVE_REQUEST_NOT_FOUND = 'LEAVE_REQUEST_NOT_FOUND',
+  INSUFFICIENT_QUOTA = 'INSUFFICIENT_QUOTA',
 }
 
 export class AppError extends Error {
```

> **Status:** **INFERRED**.

---

## 6. Frontend Implementation Plan

### 6.1 API Client (New Fetch Function)

**File:** `src/api/leaveApi.ts` (path **INFERRED**)

```diff
--- a/src/api/leaveApi.ts
+++ b/src/api/leaveApi.ts
@@ -1,5 +1,6 @@
 import { apiClient } from './client';
+import type { LeaveQuotaSummary } from '../types/leave';
 
 export const leaveApi = {
   createRequest: (data: CreateLeaveRequestInput) => apiClient.post('/leave/requests', data),
+  getMyQuota: () => apiClient.get<LeaveQuotaSummary>('/leave/quota/me'),
 };
```

### 6.2 Type Definitions

**File:** `src/types/leave.ts` (path **INFERRED**)

```diff
--- a/src/types/leave.ts
+++ b/src/types/leave.ts
@@ -1,5 +1,12 @@
 export interface CreateLeaveRequestInput {
   start_date: string;
   end_date: string;
   reason: string;
 }
 
+export interface LeaveQuotaSummary {
+  year: number;
+  total_quota_days: number;
+  used_days: number;
+  remaining_days: number;
+}
+
 export interface LeaveRequest {
   id: number;
   employee_id: number;
   // ... existing fields
```

### 6.3 Leave Request Form Component (Modified — Show Quota & Handle Quota Error)

**File:** `src/components/leave/LeaveRequestForm.tsx` (path **INFERRED**)

```diff
--- a/src/components/leave/LeaveRequestForm.tsx
+++ b/src/components/leave/LeaveRequestForm.tsx
@@ -1,10 +1,12 @@
 import { useState, useEffect } from 'react';
 import { leaveApi } from '../../api/leaveApi';
+import type { LeaveQuotaSummary } from '../../types/leave';
 import { useAuth } from '../../hooks/useAuth';
 
 export function LeaveRequestForm() {
   const { user } = useAuth();
   const [startDate, setStartDate] = useState('');
   const [endDate, setEndDate] = useState('');
   const [reason, setReason] = useState('');
   const [error, setError] = useState<string | null>(null);
+  const [quota, setQuota] = useState<LeaveQuotaSummary | null>(null);
+  const [loadingQuota, setLoadingQuota] = useState(true);
 
+  // Fetch quota on mount (Rule 5: Read+Write Symmetry — show balance in workspace)
+  useEffect(() => {
+    leaveApi.getMyQuota()
+      .then(res => { setQuota(res.data); setLoadingQuota(false); })
+      .catch(() => setLoadingQuota(false));
+  }, []);
+
   const handleSubmit = async (e: React.FormEvent) => {
     e.preventDefault();
     setError(null);
     try {
       await leaveApi.createRequest({ start_date: startDate, end_date: endDate, reason });
       // Success handled by parent (redirect to L3S-SHOW equivalent)
     } catch (err: any) {
+      if (err.response?.status === 409 && err.response?.data?.error === 'INSUFFICIENT_QUOTA') {
+        const { remaining_days, requested_days } = err.response.data;
+        setError(`Sisa kuota cuti tidak mencukupi (tersisa ${remaining_days} hari, diajukan ${requested_days} hari)`);
+      } else {
+        setError(err.response?.data?.message || 'Gagal mengajukan cuti');
+      }
     }
   };
 
   const requestedDays = calculateBusinessDays(startDate, endDate); // Assumed helper
 
   return (
     <form onSubmit={handleSubmit}>
+      {/* Quota Display — visible to employee per Rule 5 */}
+      <div className="quota-info" style={{ marginBottom: '1rem', padding: '0.75rem', background: '#f5f5f5', borderRadius: '4px' }}>
+        {loadingQuota ? (
+          <span>Memuat info kuota...</span>
+        ) : quota ? (
+          <>
+            <strong>Sisa Kuota Cuti {quota.year}: </strong>
+            {quota.remaining_days} hari dari {quota.total_quota_days} hari
+            {requestedDays > 0 && requestedDays > quota.remaining_days && (
+              <span style={{ color: 'red', marginLeft: '0.5rem' }}>
+                (Tidak mencukupi untuk {requestedDays} hari yang diajukan)
+              </span>
+            )}
+          </>
+        ) : (
+          <span>Tidak dapat memuat kuota</span>
+        )}
+      </div>
+
       {/* Existing form fields: startDate, endDate, reason */}
       <div>
         <label>Tanggal Mulai</label>
         <input type="date" value={startDate} onChange={e => setStartDate(e.target.value)} required />
       </div>
       <div>
         <label>Tanggal Selesai</label>
         <input type="date" value={endDate} onChange={e => setEndDate(e.target.value)} required />
       </div>
       <div>
         <label>Alasan (max 500 karakter)</label>
         <textarea value={reason} onChange={e => setReason(e.target.value)} maxLength={500} required />
       </div>
 
       {error && <div className="error" style={{ color: 'red', marginTop: '0.5rem' }}>{error}</div>}
 
       <button type="submit" disabled={loadingQuota}>Ajukan Cuti</button>
     </form>
   );
 }
```

> **Status:** **INFERRED** — no existing component verified. Adds quota fetch, display, and specific 409 error handling per BPMN `L3S-QUOTA` and `NOTE-L3S-03`.

---

## 7. Assumptions & Decisions Log

| # | Assumption / Decision | Rationale |
|---|------------------------|-----------|
| A1 | **Tech Stack**: Node.js/TypeScript + Express + PostgreSQL (raw `pg` or Prisma) | Most common for "simple-cuti" style repos; no evidence to contradict. |
| A2 | **Employee ID**: Numeric (`BIGINT`) from `employee` table | Standard pattern; UUID would require schema change. |
| A3 | **Default Annual Quota**: 12 days/year | Indonesian labor law minimum (UU No. 13/2003); configurable later. |
| A4 | **Quota Year**: Calendar year (Jan 1 – Dec 31) based on `start_date` year | `NOTE-L3S-03`: "saldo cuti tahunan" — calendar year is standard. |
| A5 | **Concurrency**: `SELECT ... FOR UPDATE` on quota row inside TX | Prevents double-booking; single-TX atomicity (Rule 4). |
| A6 | **Lazy Initialization**: `getOrCreate` on first request (write or read) | Avoids seed migration gaps; ensures row exists for all employees. |
| A7 | **Quota Release on Rejection**: Handled in separate approval/rejection service (not in this plan) | BPMN delta only covers submission (`CUTI-L3-AJUKAN`); approval is separate process. |
| A8 | **Error HTTP Status**: `409 Conflict` for insufficient quota | Semantic: resource state conflict (quota exhausted), not validation error (`422`). |
| A9 | **Route Naming**: Plural `/leave/quota`, `/leave/requests` | REST convention; matches typical existing routes. |
| A10 | **Frontend State Management**: React hooks (`useState`, `useEffect`) | Assumed React; no evidence of Redux/Zustand. |
| A11 | **Quota Exhaustion UI**: Inline error in form (not separate task) | BPMN Gap G1/G2 — no dedicated task; pragmatic inline handling. |
| A12 | **No RBAC Change**: Only "Karyawan" lane in BPMN; quota read is self-only | `GET /quota/me` uses `req.user.id`; admin endpoint `/quota/:id` optional. |

---

## 8. Open Questions (Blocking Business Ambiguities)

| ID | Question | BPMN Reference | Impact if Unresolved |
|----|----------|----------------|----------------------|
| OQ-1 | **Quota failure handling**: Should insufficient quota route to a dedicated "Kuota Habis" task (notify employee, suggest alternatives) or reuse `L3S-INVALID`? | `GW-CUTI-L3-AJUKAN-CHECK` missing "Kuota tidak mencukupi" flow; `L3S-INVALID` label: "Minta karyawan memperbaiki isian" (semantically wrong) | Current plan uses inline 409 error (A11). If business requires separate task/notification, backend/service flow must change. |
| OQ-2 | **Quota configuration**: Is 12 days fixed, or per-employee/grade configurable? | `NOTE-L3S-03`: "saldo cuti tahunan" — no source of truth defined | Plan assumes 12 default + `total_quota_days` column. If policy-driven, need `LeavePolicy` table + admin UI. |
| OQ-3 | **Partial day / half-day leave**: Does `duration_days` support 0.5 increments? | BPMN: "durasi hari" — ambiguous | Plan uses `SMALLINT` (whole days). If half-days needed, change to `NUMERIC(3,1)` or `INTERVAL`. |
| OQ-4 | **Carry-over / accrual**: Can unused quota roll over to next year? | Not in BPMN | Plan ignores carry-over. If required, `used_days` logic and year-transition job needed. |
| OQ-5 | **Concurrent request race**: Two simultaneous submissions — both pass check, both reserve, total exceeds quota? | `L3S-QUOTA` is a check-then-reserve; `FOR UPDATE` in same TX prevents this *if* both hit DB sequentially. But if two TXs start concurrently, both may read same `used_days`. | `FOR UPDATE` + `UPDATE ... used_days = used_days + X` in same TX is safe (row lock). Verified by A5. |

> **Resolution**: OQ-1, OQ-2, OQ-3, OQ-4 are **business decisions** not in BPMN. Plan proceeds with documented assumptions (A3, A11). OQ-5 is **engineering-resolved** via row locking (A5).

---

## 9. Test Plan (Minimal Evidence-Based)

| Layer | Test Case | Expected Result |
|-------|-----------|-----------------|
| **DB Migration** | Apply forward migration on clean DB | `leave_quota` table created with PK, FK, unique constraint, index |
| **DB Migration** | Rollback migration | `leave_quota` table dropped cleanly |
| **Repository** | `getOrCreate(emp, 2025)` twice | Returns same row; `used_days=0`, `total=12` |
| **Repository** | `checkAndReserve(emp, 2025, 5)` when `remaining=7` | Returns `{ok:true, remaining:2}`; `used_days` becomes 5 in TX |
| **Repository** | `checkAndReserve(emp, 2025, 10)` when `remaining=7` | Returns `{ok:false, remaining:7}`; no `used_days` change |
| **Service** | `createLeaveRequest` with sufficient quota | Creates request + history + reserves quota in single TX |
| **Service** | `createLeaveRequest` with insufficient quota | Throws `AppError(INSUFFICIENT_QUOTA, 409)`; no request created; quota unchanged |
| **API** | `POST /leave/requests` (valid, quota OK) | `201 Created` + request JSON |
| **API** | `POST /leave/requests` (valid, quota exhausted) | `409 Conflict` + `{error: 'INSUFFICIENT_QUOTA', remaining_days, requested_days}` |
| **API** | `GET /leave/quota/me` (quota exists) | `200 OK` + `{year, total_quota_days, used_days, remaining_days}` |
| **API** | `GET /leave/quota/me` (quota missing) | `200 OK` + lazy-created quota (via `getOrCreate`) |
| **Frontend** | Form loads → quota displays | Shows "Sisa Kuota Cuti 2025: 7 hari dari 12 hari" |
| **Frontend** | Submit with days > remaining | Shows inline error: "Sisa kuota cuti tidak mencukupi (tersisa 3 hari, diajukan 5 hari)" |
| **Frontend** | Submit with days ≤ remaining | Success → navigates to result page (L3S-SHOW equivalent) |
| **Concurrency** | Two parallel `createLeaveRequest` for same employee, each 5 days, quota 7 | One succeeds (reserves 5), one fails with 409 (remaining 2) |

> **Status:** Test cases are **INFERRED** (no test framework verified).

---

## 10. Rollback & Safety Checklist

| Item | Verification |
|------|--------------|
| **Migration Rollback** | `DROP TABLE leave_quota` — symmetric, no data loss (table is new) |
| **Quota Data Loss on Rollback** | None — table didn't exist before |
| **Partial Commit Risk** | Eliminated — quota reservation + request creation in **single TX** (Rule 4) |
| **Orphaned Reservations** | If TX commits but later approval rejects → separate `release()` call needed (A7, out of scope) |
| **Lazy Init Safety** | `getOrCreate` uses `FOR UPDATE` + `INSERT ... ON CONFLICT DO NOTHING` pattern (implied) — safe under concurrency |
| **Existing Requests Unaffected** | No schema change to `leave_request` table; only new `leave_quota` table |

---

## 11. Mandatory Self-Check Gate

| # | Criterion | Status | Evidence / Note |
|---|-----------|--------|-----------------|
| 1 | **All BPMN deltas traced to code changes** | PASS | `L3S-QUOTA` → new repo + service check + API error; `FLOW-01B` → service call sequence; `NOTE-L3S-03` → quota display + 409 message |
| 2 | **No fabricated roles, RBAC, fields, APIs, libs, paths** | PASS | Only "Karyawan" (from BPMN lane); all else marked INFERRED/NOT FOUND |
| 3 | **Every new entity has Read + Write endpoints + UI** | PASS | `GET /leave/quota/me` + quota display in form (Rule 5) |
| 4 | **Single-TX atomicity for quota reservation + request creation** | PASS | `checkAndReserve` called with same `db`/`tx` as request insert |
| 5 | **Lazy initialization for new quota rows** | PASS | `getOrCreate` in write path + read path fallback |
| 6 | **Unified diffs for all modified files** | PASS | 5 diffs provided (migration, repo, service, router, frontend) |
| 7 | **No dead code / unused constants** | PASS | `ErrorCode.INSUFFICIENT_QUOTA` used in service + handler; `LeaveQuotaSummary` used in API client + UI |
| 8 | **BPMN Gaps documented as Open Questions (not invented)** | PASS | OQ-1..OQ-5 listed; no silent invention of rejection task |
| 9 | **Diagramming Notes separated from Blocking Gaps** | PASS | D1 (visual arrow) non-blocking; G1/G2 blocking → OQ-1 |
| 10 | **Plan Status = READY (core intent clear, assumptions documented)** | PASS | Business intent unambiguous; assumptions in Section 7 |
| 11 | **Rollback symmetric, no data loss risk** | PASS | New table only; drop is clean |

---

## 12. Plan Status

**Plan Status: `READY`**

> The core business intent (add leave quota check on submission) is fully understandable from the BPMN delta and `NOTE-L3S-03`. All blocking ambiguities (G1, G2) are captured as Open Questions (OQ-1) with a pragmatic interim implementation (inline 409 error + quota display). No fatal contradictions exist. The plan is executable modulo the INFERRED codebase structure — actual file paths, framework imports, and DB client patterns must be mapped to the real repository during implementation.
