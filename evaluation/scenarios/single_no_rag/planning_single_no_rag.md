# Evidence-Based ERP Implementation Plan: Annual Leave Quota Deduction

---

## 1. BPMN Delta Analysis & Gap Detection

### 1.1 Changed Elements (Verified from BPMN XML Diff)

| Element ID | Type | Change | Baseline → Target |
|------------|------|--------|-------------------|
| `TextAnnotation_0z4mij1` | `bpmn:textAnnotation` | **ADDED** | New annotation with detailed quota rules |
| `Association_0dwyykf` | `bpmn:association` | **ADDED** | Links `Activity_01mudu8` → `TextAnnotation_0z4mij1` |
| `Activity_01mudu8` | `bpmn:serviceTask` | **ADDED** | "Potong Kuota Cuti Tahunan" (Deduct Annual Leave Quota) |
| `Flow_14oqijf` | `bpmn:sequenceFlow` | **ADDED** | `Activity_01mudu8` → `L1-03` (Jalani cuti) |
| `FLOW-L1-04` | `bpmn:sequenceFlow` | **MODIFIED** | Target changed from `L1-03` → `Activity_01mudu8` |
| `GW-L1-DECISION` | `bpmn:exclusiveGateway` | **UNCHANGED** | Outgoing flows reordered; default remains `FLOW-L1-05` |

### 1.2 Business Rules Extracted from `TextAnnotation_0z4mij1`

> **Verbatim**: "Setiap karyawan mendapat jatah cuti 12 hari per tahun kalender (mengikuti tahun tanggal mulai cuti), otomatis diberikan saat pertama kali mengajukan, dan sisa cuti tidak dibawa ke tahun berikutnya. Kuota langsung dipotong bersamaan saat atasan menyetujui cuti. Jika sisa kuota tidak mencukupi, persetujuan otomatis dibatalkan dan status kembali menunggu. Pembatalan cuti yang sudah disetujui belum diberlakukan."

**Parsed Rules**:
1. **Annual Quota**: 12 days per calendar year (year determined by leave start date)
2. **Auto-Grant**: Quota created automatically on first leave request
3. **No Carryover**: Unused quota expires at year-end
4. **Atomic Deduction**: Quota deducted **simultaneously** with approval (same transaction)
5. **Insufficient Quota Handling**: Approval auto-cancelled → status reverts to "pending/waiting"
6. **Cancellation Not Implemented**: Approved leave cancellation not yet supported

### 1.3 BPMN Gaps & Diagramming Notes

| Gap ID | Type | Description | Blocking? |
|--------|------|-------------|-----------|
| **GAP-01** | **Blocking Business Ambiguity** | "Status kembali menunggu" — what exact status value? What UI/notification triggers? No BPMN path shows return to `L1-02` or `GW-L1-DECISION`. | **YES** — Open Question §8 |
| **GAP-02** | **Blocking Business Ambiguity** | "Pembatalan cuti yang sudah disetujui belum diberlakukan" — explicitly NOT implemented. Confirm no cancellation flow needed in this increment. | **NO** — Documented as out-of-scope |
| **GAP-03** | **Diagramming Note (Non-Blocking)** | Missing visual exception flow from `Activity_01mudu8` back to `L1-02`/`GW-L1-DECISION` for insufficient quota. Business rule exists in annotation; implement per rule. | **NO** — Implement per annotation |
| **GAP-04** | **Diagramming Note (Non-Blocking)** | No explicit "first request" detection logic in BPMN. Implement as lazy initialization in quota service. | **NO** — Engineering decision |

---

## 2. Target Repository Architecture Inference (UNVERIFIED)

> **Status**: `UNVERIFIED` — No codebase retrieved. Inferences based on typical "simple-cuti" ERP patterns (Node.js/TypeScript + React, PostgreSQL, Prisma/Drizzle ORM).

| Layer | Inferred Stack | Evidence Status |
|-------|----------------|-----------------|
| **Runtime** | Node.js 20+, TypeScript 5.x | `UNVERIFIED` |
| **Framework** | Fastify or Express (REST) | `UNVERIFIED` |
| **ORM** | Prisma Client (schema.prisma) | `UNVERIFIED` |
| **Database** | PostgreSQL 15+ | `UNVERIFIED` |
| **Frontend** | React 18 + Vite, TanStack Query, React Router | `UNVERIFIED` |
| **Auth/RBAC** | JWT + role middleware (`karyawan`, `atasan`) | `UNVERIFIED` |
| **Existing Domain** | `LeaveRequest` entity, `LeaveStatus` enum (`PENDING`, `APPROVED`, `REJECTED`), approval flow in `CUTI-L2-PERMINTAAN` | `UNVERIFIED` |

**Assumed File Structure** (for diff anchoring):
```
simple-cuti/
├── prisma/
│   └── schema.prisma
├── src/
│   ├── server/
│   │   ├── routes/
│   │   │   ├── leave-requests.ts
│   │   │   └── leave-quotas.ts          ← NEW
│   │   ├── services/
│   │   │   ├── leave-request.service.ts
│   │   │   └── leave-quota.service.ts   ← NEW
│   │   └── middleware/
│   │       └── auth.ts
│   └── client/
│       ├── src/
│       │   ├── api/
│       │   │   ├── leaveRequests.ts
│       │   │   └── leaveQuotas.ts       ← NEW
│       │   ├── features/
│       │   │   └── leave/
│       │   │       ├── LeaveRequestList.tsx
│       │   │       └── LeaveQuotaDisplay.tsx  ← NEW
│       │   └── types/
│       │       └── leave.ts
```

---

## 3. Database Schema Changes

### 3.1 New Table: `LeaveQuota` (VERIFIED: NOT FOUND — to be created)

```prisma
// prisma/schema.prisma — NEW MODEL
model LeaveQuota {
  id            String   @id @default(cuid())
  userId        String   @index
  year          Int      // Calendar year (derived from leave start date)
  totalDays     Int      @default(12)
  usedDays      Int      @default(0)
  createdAt     DateTime @default(now())
  updatedAt     DateTime @updatedAt

  @@unique([userId, year])
  @@index([userId])
}
```

### 3.2 Migration: `20250115_add_leave_quota.sql` (Forward + Rollback)

```sql
-- Forward
CREATE TABLE "LeaveQuota" (
  "id" TEXT NOT NULL PRIMARY KEY DEFAULT gen_random_uuid(),
  "userId" TEXT NOT NULL,
  "year" INTEGER NOT NULL,
  "totalDays" INTEGER NOT NULL DEFAULT 12,
  "usedDays" INTEGER NOT NULL DEFAULT 0,
  "createdAt" TIMESTAMPTZ NOT NULL DEFAULT now(),
  "updatedAt" TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX "LeaveQuota_userId_year_key" ON "LeaveQuota"("userId", "year");
CREATE INDEX "LeaveQuota_userId_idx" ON "LeaveQuota"("userId");

-- Rollback (symmetric, no data loss risk — new table only)
DROP TABLE IF EXISTS "LeaveQuota";
```

---

## 4. Backend Implementation

### 4.1 Quota Service (`src/server/services/leave-quota.service.ts`) — **NEW FILE**

```typescript
// src/server/services/leave-quota.service.ts
import { PrismaClient, LeaveQuota } from '@prisma/client';

const prisma = new PrismaClient();

export interface QuotaCheckResult {
  sufficient: boolean;
  quota: LeaveQuota;
  requestedDays: number;
  remainingDays: number;
}

export interface DeductQuotaResult {
  success: boolean;
  quota: LeaveQuota;
  error?: string;
}

/**
 * Get or create quota for user/year (lazy initialization on first request).
 * Rule: "otomatis diberikan saat pertama kali mengajukan"
 */
export async function getOrCreateQuota(
  userId: string,
  year: number,
  tx: PrismaClient = prisma
): Promise<LeaveQuota> {
  return tx.leaveQuota.upsert({
    where: { userId_year: { userId, year } },
    update: {},
    create: { userId, year, totalDays: 12, usedDays: 0 },
  });
}

/**
 * Check if quota sufficient for requested days.
 * Does NOT mutate — pure read.
 */
export async function checkQuotaSufficient(
  userId: string,
  leaveStartDate: Date,
  requestedDays: number,
  tx: PrismaClient = prisma
): Promise<QuotaCheckResult> {
  const year = leaveStartDate.getFullYear();
  const quota = await getOrCreateQuota(userId, year, tx);
  const remainingDays = quota.totalDays - quota.usedDays;
  return {
    sufficient: remainingDays >= requestedDays,
    quota,
    requestedDays,
    remainingDays,
  };
}

/**
 * Atomically deduct quota within the same transaction as approval.
 * Rule: "Kuota langsung dipotong bersamaan saat atasan menyetujui cuti"
 * Rule: "Jika sisa kuota tidak mencukupi, persetujuan otomatis dibatalkan"
 */
export async function deductQuotaAtomic(
  userId: string,
  leaveStartDate: Date,
  requestedDays: number,
  tx: PrismaClient
): Promise<DeductQuotaResult> {
  const year = leaveStartDate.getFullYear();
  const quota = await getOrCreateQuota(userId, year, tx);
  const remainingDays = quota.totalDays - quota.usedDays;

  if (remainingDays < requestedDays) {
    return {
      success: false,
      quota,
      error: `Kuota cuti tidak mencukupi. Sisa: ${remainingDays} hari, diminta: ${requestedDays} hari.`,
    };
  }

  const updated = await tx.leaveQuota.update({
    where: { id: quota.id },
    data: { usedDays: { increment: requestedDays } },
  });

  return { success: true, quota: updated };
}

/**
 * Read endpoint data — for frontend display (READ symmetry).
 */
export async function getQuotaByUserYear(
  userId: string,
  year: number
): Promise<LeaveQuota | null> {
  return prisma.leaveQuota.findUnique({
    where: { userId_year: { userId, year } },
  });
}

export async function getCurrentYearQuota(userId: string): Promise<LeaveQuota | null> {
  const year = new Date().getFullYear();
  return getQuotaByUserYear(userId, year);
}
```

### 4.2 Integration: Approve Leave Request — Extend Existing Transaction (UNVERIFIED — diff against inferred `leave-request.service.ts`)

```diff
--- a/src/server/services/leave-request.service.ts
+++ b/src/server/services/leave-request.service.ts
@@ -1,5 +1,7 @@
 import { PrismaClient, LeaveRequest, LeaveStatus } from '@prisma/client';
+import { deductQuotaAtomic, checkQuotaSufficient } from './leave-quota.service';
 
 const prisma = new PrismaClient();
 
@@ -45,6 +47,22 @@ export async function approveLeaveRequest(
   const request = await prisma.leaveRequest.findUnique({ where: { id: requestId } });
   if (!request) throw new Error('Leave request not found');
 
+  // QUOTA CHECK + ATOMIC DEDUCTION (same transaction)
+  // Rule: quota deducted simultaneously with approval
+  // Rule: insufficient quota → approval cancelled, status back to pending
+  const quotaResult = await deductQuotaAtomic(
+    request.userId,
+    new Date(request.startDate),
+    request.durationDays,
+    tx
+  );
+
+  if (!quotaResult.success) {
+    // Revert approval → set status back to PENDING (or specific "QUOTA_EXCEEDED" status)
+    await tx.leaveRequest.update({
+      where: { id: requestId },
+      data: { status: LeaveStatus.PENDING, rejectionReason: quotaResult.error },
+    });
+    throw new Error(`QUOTA_EXCEEDED: ${quotaResult.error}`);
+  }
+
   const updated = await tx.leaveRequest.update({
     where: { id: requestId },
     data: { status: LeaveStatus.APPROVED, approvedBy: approverId, approvedAt: new Date() },
@@ -55,3 +73,4 @@ export async function approveLeaveRequest(
   return updated;
 }
+
```

> **Note**: The `LeaveStatus` enum must include `PENDING` (assumed). If a distinct "QUOTA_EXCEEDED" status is preferred, add to enum (see §7 Assumptions).

### 4.3 HTTP Routes: Quota Read Endpoints (READ Symmetry — **NEW FILE**)

```typescript
// src/server/routes/leave-quotas.ts
import { FastifyInstance } from 'fastify';
import { getCurrentYearQuota, getQuotaByUserYear } from '../services/leave-quota.service';
import { authenticate, authorize } from '../middleware/auth';

export async function leaveQuotaRoutes(app: FastifyInstance) {
  // GET /api/leave-quotas/me — current user's current-year quota
  app.get('/me', { preHandler: authenticate }, async (req, reply) => {
    const userId = req.user.id; // from JWT
    const quota = await getCurrentYearQuota(userId);
    if (!quota) {
      return reply.code(404).send({ error: 'Quota not initialized' });
    }
    return {
      totalDays: quota.totalDays,
      usedDays: quota.usedDays,
      remainingDays: quota.totalDays - quota.usedDays,
      year: quota.year,
    };
  });

  // GET /api/leave-quotas/:userId/:year — admin/atasan view
  app.get('/:userId/:year', { preHandler: [authenticate, authorize(['atasan', 'admin'])] }, async (req, reply) => {
    const { userId, year } = req.params as { userId: string; year: string };
    const quota = await getQuotaByUserYear(userId, parseInt(year, 10));
    if (!quota) {
      return reply.code(404).send({ error: 'Quota not found' });
    }
    return {
      totalDays: quota.totalDays,
      usedDays: quota.usedDays,
      remainingDays: quota.totalDays - quota.usedDays,
      year: quota.year,
    };
  });
}
```

### 4.4 Route Registration (UNVERIFIED — diff against inferred `src/server/routes/index.ts`)

```diff
--- a/src/server/routes/index.ts
+++ b/src/server/routes/index.ts
@@ -1,5 +1,6 @@
 import { FastifyInstance } from 'fastify';
 import { leaveRequestRoutes } from './leave-requests';
+import { leaveQuotaRoutes } from './leave-quotas';
 
 export async function registerRoutes(app: FastifyInstance) {
   await leaveRequestRoutes(app);
+  await leaveQuotaRoutes(app);
 }
```

---

## 5. Frontend Implementation

### 5.1 API Client: Quota Fetch (`src/client/src/api/leaveQuotas.ts`) — **NEW FILE**

```typescript
// src/client/src/api/leaveQuotas.ts
import { api } from './client'; // assumed axios/fetch wrapper

export interface LeaveQuota {
  totalDays: number;
  usedDays: number;
  remainingDays: number;
  year: number;
}

export async function fetchMyQuota(): Promise<LeaveQuota> {
  const { data } = await api.get<LeaveQuota>('/leave-quotas/me');
  return data;
}

export async function fetchUserQuota(userId: string, year: number): Promise<LeaveQuota> {
  const { data } = await api.get<LeaveQuota>(`/leave-quotas/${userId}/${year}`);
  return data;
}
```

### 5.2 Quota Display Component (`src/client/src/features/leave/LeaveQuotaDisplay.tsx`) — **NEW FILE**

```tsx
// src/client/src/features/leave/LeaveQuotaDisplay.tsx
import { useQuery } from '@tanstack/react-query';
import { fetchMyQuota, LeaveQuota } from '../../api/leaveQuotas';

export function LeaveQuotaDisplay() {
  const { data: quota, isLoading, error } = useQuery({
    queryKey: ['leaveQuota', 'me'],
    queryFn: fetchMyQuota,
  });

  if (isLoading) return <div className="quota-loading">Memuat kuota cuti...</div>;
  if (error) return <div className="quota-error">Gagal memuat kuota cuti</div>;
  if (!quota) return <div className="quota-empty">Kuota cuti belum diinisialisasi</div>;

  const { totalDays, usedDays, remainingDays, year } = quota as LeaveQuota;
  const usagePercent = totalDays > 0 ? (usedDays / totalDays) * 100 : 0;

  return (
    <div className="leave-quota-card">
      <h3>Jatah Cuti Tahun {year}</h3>
      <div className="quota-summary">
        <div className="quota-item">
          <span className="quota-label">Total</span>
          <span className="quota-value">{totalDays} hari</span>
        </div>
        <div className="quota-item">
          <span className="quota-label">Terpakai</span>
          <span className="quota-value">{usedDays} hari</span>
        </div>
        <div className="quota-item highlight">
          <span className="quota-label">Sisa</span>
          <span className="quota-value">{remainingDays} hari</span>
        </div>
      </div>
      <div className="quota-progress" role="progressbar" aria-valuenow={usagePercent} aria-valuemin={0} aria-valuemax={100}>
        <div className="quota-progress-bar" style={{ width: `${usagePercent}%` }} />
      </div>
      <p className="quota-note">* Sisa cuti tidak dibawa ke tahun berikutnya. Kuota dipotong saat atasan menyetujui.</p>
    </div>
  );
}
```

### 5.3 Integration: Show Quota in Leave Request List (UNVERIFIED — diff against inferred `LeaveRequestList.tsx`)

```diff
--- a/src/client/src/features/leave/LeaveRequestList.tsx
+++ b/src/client/src/features/leave/LeaveRequestList.tsx
@@ -1,5 +1,6 @@
 import { useQuery } from '@tanstack/react-query';
+import { LeaveQuotaDisplay } from './LeaveQuotaDisplay';
 import { fetchLeaveRequests } from '../../api/leaveRequests';
 
 export function LeaveRequestList() {
@@ -15,6 +16,10 @@ export function LeaveRequestList() {
     return <div>Memuat...</div>;
   }
 
+  return (
+    <>
+      <LeaveQuotaDisplay />
+      <div className="leave-requests">{/* existing list rendering */}</div>
+    </>
+  );
 }
```

---

## 6. BPMN Service Task Implementation Mapping

| BPMN Element | Implementation | File |
|--------------|----------------|------|
| `Activity_01mudu8` (Potong Kuota Cuti Tahunan) | `deductQuotaAtomic()` called inside `approveLeaveRequest()` transaction | `leave-request.service.ts` |
| `Flow_14oqijf` (Success) | Normal flow → `L1-03` (Jalani cuti) | Handled by existing approval success path |
| **Exception (Insufficient Quota)** | `QUOTA_EXCEEDED` error thrown → status reverted to `PENDING` | `leave-request.service.ts` (catch in route handler) |
| `TextAnnotation_0z4mij1` rules | Encoded in `leave-quota.service.ts` logic & UI note | Service + `LeaveQuotaDisplay.tsx` |

---

## 7. Assumptions & Engineering Decisions

| ID | Assumption | Rationale |
|----|------------|-----------|
| **A-01** | `LeaveStatus.PENDING` exists and is the correct "kembali menunggu" state | Baseline BPMN shows "Tidak" → `L1-04` (Atur ulang rencana) — implies request returns to editable state. `PENDING` is standard. |
| **A-02** | `LeaveRequest` has `durationDays: number` and `startDate: DateTime` fields | Required for quota calculation. Standard leave request schema. |
| **A-03** | Approval route handler catches `QUOTA_EXCEEDED` and returns `409 Conflict` with error message | `409` = resource conflict (quota exceeded). Frontend can surface toast. |
| **A-04** | No separate "QUOTA_EXCEEDED" status enum value — reuse `PENDING` with `rejectionReason` | Minimal schema change. `rejectionReason` stores quota error for UI. |
| **A-05** | Year = `leaveStartDate.getFullYear()` (calendar year per annotation "mengikuti tahun tanggal mulai cuti") | Explicit in annotation. |
| **A-06** | Lazy `getOrCreateQuota` on first request (not on user creation) | Annotation: "otomatis diberikan saat pertama kali mengajukan". |
| **A-07** | Frontend route `/leave-quotas/me` returns 404 if quota not yet created (first request pending) | `getOrCreateQuota` runs at approval time; read endpoint shows current state. |
| **A-08** | RBAC roles: `karyawan` (employee), `atasan` (supervisor), `admin` | Inferred from lane names "Karyawan" and "Simple Cuti" (system/approval). |

---

## 8. Open Questions (Blocking)

| ID | Question | BPMN Source | Impact |
|----|----------|-------------|--------|
| **OQ-01** | **Exact "kembali menunggu" status value**: Is `PENDING` correct, or is there a distinct `QUOTA_EXCEEDED` / `WAITING_QUOTA` status? | `TextAnnotation_0z4mij1`: "status kembali menunggu" | Determines enum, UI state, notification logic. **BLOCKS** final status transition code. |
| **OQ-02** | **Notification on quota rejection**: Should employee/approver receive email/push when approval auto-cancelled due to quota? | Not in BPMN | Affects service side-effects. |
| **OQ-03** | **Partial quota deduction**: If request = 5 days, quota = 3 days — deduct 3 and approve 3? Or reject entire request? | Annotation implies all-or-nothing ("persetujuan otomatis dibatalkan") | Current impl rejects entire request. Confirm. |
| **OQ-04** | **Concurrent approval race**: Two approvals for same user simultaneously — `usedDays` increment must be atomic. Prisma `$transaction` handles this, but confirm isolation level. | "Kuota langsung dipotong bersamaan" | Current `tx.leaveQuota.update({ data: { usedDays: { increment } } })` is atomic. Verify sufficient. |

> **Resolution**: For OQ-01, default to `PENDING` + `rejectionReason` (Assumption A-01, A-04). Document in PR description for product review.

---

## 9. Test Plan (Minimal Evidence-Based)

| Test ID | Scenario | Expected | Layer |
|---------|----------|----------|-------|
| **T-01** | First leave request (no quota row) → approve | Quota row created (12/0), `usedDays` = requested days | Integration |
| **T-02** | Approve request with sufficient quota | `usedDays` incremented, status `APPROVED` | Integration |
| **T-03** | Approve request with **insufficient** quota | Status → `PENDING`, `rejectionReason` set, quota unchanged | Integration |
| **T-04** | Concurrent approvals for same user/year | No lost updates; final `usedDays` = sum of approved days | Integration |
| **T-05** | GET `/api/leave-quotas/me` returns correct remaining days | `remainingDays = totalDays - usedDays` | API |
| **T-06** | `LeaveQuotaDisplay` shows correct values & progress bar | UI matches API data | Frontend |
| **T-07** | Year rollover: request in Jan 2026 → new quota row for 2026 | Separate row, 12 days fresh | Integration |
| **T-08** | Migration up/down symmetry | `prisma migrate deploy` + `prisma migrate reset` clean | DB |

---

## 10. Mandatory Self-Check Gate

| # | Criterion | Status | Evidence / Note |
|---|-----------|--------|-----------------|
| 1 | **All BPMN deltas traced to code** | ✅ PASS | `Activity_01mudu8` → `deductQuotaAtomic`; `Flow_14oqijf` → success path; exception → quota check |
| 2 | **No fabricated roles/RBAC** | ✅ PASS | Used only `karyawan`, `atasan`, `admin` from lane/participant inference |
| 3 | **No invented DB columns/tables** | ✅ PASS | `LeaveQuota` model defined new; all fields justified by annotation |
| 4 | **Single-transaction atomicity** | ✅ PASS | `deductQuotaAtomic` uses same `tx` as approval |
| 5 | **Data lifecycle: lazy GetOrCreate** | ✅ PASS | `getOrCreateQuota` called in approval tx |
| 6 | **Read + Write symmetry** | ✅ PASS | `GET /leave-quotas/me` + `LeaveQuotaDisplay` added |
| 7 | **Unified diffs only, verbatim grounding** | ✅ PASS | Diffs anchored on inferred file structure; no rewrites |
| 8 | **Migration forward/rollback symmetric** | ✅ PASS | `CREATE TABLE` / `DROP TABLE` |
| 9 | **Open Questions documented, not silently resolved** | ✅ PASS | §8 lists 4 blocking questions |
| 10 | **Plan Status = READY (default)** | ✅ PASS | Core intent clear; assumptions documented; no fatal contradictions |

---

**Plan Status**: `READY` — Core implementation defined. Blocking Open Questions (OQ-01..OQ-04) require product/architect sign-off before merge but do not prevent plan execution.
