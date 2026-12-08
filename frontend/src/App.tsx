import { lazy, Suspense } from "react"
import { Navigate, Route, Routes } from "react-router-dom"

import { UrlInputPage } from "@/pages/UrlInputPage"

// The landing page is what most visitors load, and it shouldn't pay for the
// results dashboard (charts included) that only a finished audit needs.
const AuditProgressPage = lazy(() =>
  import("@/pages/AuditProgressPage").then((m) => ({ default: m.AuditProgressPage }))
)
const AuditResultsPage = lazy(() =>
  import("@/pages/AuditResultsPage").then((m) => ({ default: m.AuditResultsPage }))
)

function App() {
  return (
    <div className="min-h-svh bg-background">
      <Suspense fallback={<div className="min-h-svh" aria-busy="true" />}>
        <Routes>
          <Route path="/" element={<UrlInputPage />} />
          <Route path="/progress" element={<AuditProgressPage />} />
          <Route path="/results" element={<AuditResultsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </div>
  )
}

export default App
