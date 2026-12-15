import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import Navbar from "../components/Navbar";
import { api } from "../api";
import {
  entryMeta,
  formatRunTime,
  houseLink,
  runSummary,
  type ImportEntry,
  type ImportRun,
} from "../utils/importRuns";

const SECTIONS: { key: "created" | "updated" | "offline"; label: string; color: string }[] = [
  { key: "created", label: "新增物件", color: "var(--brand)" },
  { key: "updated", label: "更新物件", color: "var(--accent)" },
  { key: "offline", label: "已下架物件", color: "var(--text-muted)" },
];

function EntryItem({ entry }: { entry: ImportEntry }) {
  const link = houseLink(entry);
  const meta = entryMeta(entry);
  return (
    <li style={{ padding: "10px 0", borderTop: "1px solid var(--border-light)" }}>
      {link ? (
        <Link to={link} style={{ color: "var(--text)", fontWeight: 600, fontSize: 14, textDecoration: "none" }}>
          {entry.title}
        </Link>
      ) : (
        <span style={{ color: "var(--text)", fontWeight: 600, fontSize: 14 }}>{entry.title}</span>
      )}
      {meta && <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 3 }}>{meta}</div>}
    </li>
  );
}

function RunCard({ run, defaultOpen }: { run: ImportRun; defaultOpen: boolean }) {
  return (
    <section className="card" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", justifyContent: "space-between", gap: 10 }}>
        <h3 style={{ margin: 0, fontSize: 18, fontWeight: 700, color: "var(--text)" }}>{formatRunTime(run.ran_at)}</h3>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
          {runSummary(run).map(({ label, value }) => (
            <span
              key={label}
              style={{
                fontSize: 12,
                fontWeight: 600,
                padding: "4px 10px",
                borderRadius: 99,
                background: value > 0 ? "var(--brand-xlight)" : "transparent",
                border: "1px solid var(--border-light)",
                color: value > 0 ? "var(--text-sub)" : "var(--text-muted)",
              }}
            >
              {label} {value}
            </span>
          ))}
        </div>
      </div>

      {SECTIONS.map(({ key, label, color }) => {
        const entries = run[key];
        if (entries.length === 0) return null;
        return (
          <details key={key} open={defaultOpen}>
            <summary style={{ cursor: "pointer", fontSize: 14, fontWeight: 700, color: "var(--text-sub)", padding: "4px 0" }}>
              <span
                aria-hidden="true"
                style={{ display: "inline-block", width: 8, height: 8, borderRadius: 99, background: color, marginRight: 8, verticalAlign: "middle" }}
              />
              {label}（{entries.length}）
            </summary>
            <ul style={{ listStyle: "none", margin: "6px 0 0", padding: 0 }}>
              {entries.map((entry, i) => (
                <EntryItem key={`${entry.house_id ?? "x"}-${i}`} entry={entry} />
              ))}
            </ul>
          </details>
        );
      })}

      {SECTIONS.every(({ key }) => run[key].length === 0) && (
        <p style={{ margin: 0, fontSize: 13, color: "var(--text-muted)" }}>這次沒有新增、更新或下架的物件</p>
      )}
    </section>
  );
}

export default function ImportRunsPage() {
  const [runs, setRuns] = useState<ImportRun[] | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    api
      .get<ImportRun[]>("/api/import-runs", { params: { limit: 30 } })
      .then((res) => setRuns(res.data))
      .catch(() => setError(true));
  }, []);

  return (
    <div style={{ minHeight: "100svh", paddingBottom: 80 }}>
      <Navbar />

      <div className="page-wrapper">
        <div style={{ marginBottom: 32 }}>
          <h2 style={{ fontSize: 30, fontWeight: 700, color: "var(--text)", letterSpacing: "-0.5px", margin: 0 }}>
            匯入紀錄
          </h2>
          <p style={{ marginTop: 6, fontSize: 14, color: "var(--text-muted)", fontWeight: 500 }}>
            每日任務的結果：新增、更新與下架的物件，最近 30 次
          </p>
        </div>

        {error ? (
          <p style={{ color: "var(--text-muted)" }}>讀取失敗，請稍後再試</p>
        ) : runs === null ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            {[1, 2, 3].map((i) => (
              <div key={i} style={{ height: 80, borderRadius: 18, background: "var(--brand-xlight)", opacity: 1 - (i - 1) * 0.25 }} />
            ))}
          </div>
        ) : runs.length === 0 ? (
          <p style={{ color: "var(--text-muted)" }}>還沒有匯入紀錄，每日任務跑過一次後就會出現</p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
            {runs.map((run, i) => (
              <RunCard key={run.id} run={run} defaultOpen={i === 0} />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
