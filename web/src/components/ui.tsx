import type {ReactNode} from "react";

export type Tone = "good" | "warn" | "bad" | "info" | "off";

export function Badge({tone, children}: {tone: Tone; children: ReactNode}) {
  return (
    <span className={`badge tone-${tone}`}>
      <i />
      {children}
    </span>
  );
}

export function Card({
  title,
  status,
  actions,
  children,
  flush = false,
}: {
  title: string;
  status?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  flush?: boolean;
}) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>{title}</h2>
        {status}
      </div>
      {children && (flush ? children : <div className="card-body">{children}</div>)}
      {actions && <div className="card-actions">{actions}</div>}
    </section>
  );
}

export function Message({tone = "info", children}: {tone?: "info" | "good" | "warn" | "bad"; children?: ReactNode}) {
  if (!children) return null;
  return <div className={`message ${tone === "info" ? "" : tone}`}>{children}</div>;
}

export function Metric({label, value, unit}: {label: string; value: ReactNode; unit?: string}) {
  return (
    <div className="metric">
      <span>{label}</span>
      <strong>{value}</strong>
      {unit && <small> {unit}</small>}
    </div>
  );
}

export function Keys({states}: {states: Record<string, boolean> | undefined}) {
  return (
    <div className="keys">
      {Object.entries(states ?? {}).map(([name, on]) => (
        <span key={name} className={`key ${on ? "on" : ""}`}>
          {name}
        </span>
      ))}
    </div>
  );
}

export function PageHead({title, children}: {title: string; children?: ReactNode}) {
  return (
    <div className="page-head">
      <h1>{title}</h1>
      {children && <p>{children}</p>}
    </div>
  );
}

/** Map a link/state string from the service to a badge tone. */
export function linkTone(link: string | undefined): Tone {
  switch (link) {
    case "ACTIVE":
    case "ARMED":
    case "TRACKED":
    case "RUNNING":
      return "good";
    case "CONNECTING":
    case "SEARCHING":
    case "LISTENING":
    case "PARTIAL":
    case "PAUSED":
    case "STARTING":
    case "CALIBRATING":
      return "warn";
    case "STALE":
    case "FAULT":
    case "LOST":
    case "NO_CAMERA":
    case "DEGRADED":
      return "bad";
    default:
      return "off";
  }
}
