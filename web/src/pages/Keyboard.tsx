import {useEffect, useState} from "react";

import {send, useAction, useLive} from "../api";
import {Badge, Card, Keys, Message, PageHead, linkTone} from "../components/ui";

type Mapping = Record<"F1" | "F2" | "F3", string>;

export default function Keyboard() {
  const {input} = useLive();
  const {run, busy, error} = useAction();
  const keyboard = input?.keyboard;
  const handle = input?.handle;
  const [mapping, setMapping] = useState<Mapping | null>(null);
  const [saved, setSaved] = useState("");

  useEffect(() => {
    if (keyboard && mapping === null) setMapping(keyboard.mapping);
  }, [keyboard, mapping]);

  const save = () =>
    mapping &&
    run(async () => {
      await send("/api/mapping", mapping, "PUT");
      setSaved("Mapping saved. Output stays disarmed.");
    });

  return (
    <>
      <PageHead title="Keyboard output">
        Sends real key presses to games from the Wi-Fi handle buttons and the Forward Run Lab movement gesture. Start in a harmless text editor.
      </PageHead>
      <div className="grid two">
        <Card
          title="Output"
          status={<Badge tone={linkTone(keyboard?.state)}>{keyboard?.state ?? "—"}</Badge>}
          actions={
            <>
              <button disabled={busy || !keyboard?.available || keyboard.armed || handle?.link !== "ACTIVE"} onClick={() => run(() => send("/api/control/arm"))}>
                {keyboard?.paused ? "Resume" : "Arm"}
              </button>
              <button className="secondary" disabled={busy || !keyboard?.armed} onClick={() => run(() => send("/api/control/pause"))}>
                Pause
              </button>
              <button className="danger" disabled={busy || keyboard?.state === "DISARMED" || keyboard?.state === "STOPPED"} onClick={() => run(() => send("/api/control/disarm"))}>
                Disarm
              </button>
            </>
          }
        >
          <dl className="kv">
            <dt>Adapter</dt>
            <dd>{keyboard?.adapter}</dd>
            <dt>Keys held</dt>
            <dd>{keyboard?.pressed_keys.length ? keyboard.pressed_keys.join(", ") : "None"}</dd>
            <dt>Handle</dt>
            <dd>{handle?.link ?? "—"}</dd>
          </dl>
          <Message tone="bad">{error ?? keyboard?.last_error}</Message>
          <Message tone="warn">{keyboard?.unavailable_reason}</Message>
          {keyboard?.available && <Message>{keyboard.reason}</Message>}
        </Card>

        <Card
          title="Button mapping"
          actions={
            <button className="secondary" disabled={busy || !mapping || keyboard?.armed || keyboard?.paused} onClick={save}>
              Save mapping
            </button>
          }
        >
          <Keys states={handle ? {F1: handle.button_states.F1, F2: handle.button_states.F2, F3: handle.button_states.F3} : undefined} />
          <div className="grid three" style={{marginTop: 14}}>
            {(["F1", "F2", "F3"] as const).map(name => (
              <label key={name}>
                {name} key
                <input
                  style={{width: "100%", marginTop: 5}}
                  maxLength={16}
                  value={mapping?.[name] ?? ""}
                  onChange={event => {
                    setSaved("");
                    setMapping(current => (current ? {...current, [name]: event.target.value} : current));
                  }}
                />
              </label>
            ))}
          </div>
          <Message tone="good">{saved}</Message>
        </Card>
      </div>
    </>
  );
}
