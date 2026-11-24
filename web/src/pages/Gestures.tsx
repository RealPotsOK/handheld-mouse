import {Card, PageHead} from "../components/ui";

const PROFILE_KEY = "gesture-game.personal-gestures.body.v2";

function savedProfile(): boolean {
  try {
    return Boolean(localStorage.getItem(PROFILE_KEY));
  } catch {
    return false;
  }
}

export default function Gestures() {
  const saved = savedProfile();
  return (
    <>
      <PageHead title="Body gestures">
        Teach your own movements for game directions, then practice them or use them in the Forward Run Lab.
      </PageHead>
      <div className="grid two">
        <Card
          title="Gesture Studio"
          status={<span className="muted small">{saved ? "Profile saved in this browser" : "No saved gestures"}</span>}
          actions={
            <a className="button" href="/studio">
              Open Gesture Studio
            </a>
          }
        >
          <p>Record a resting stance, then one continuous 12-second recording for each direction: forward, backward, left and right.</p>
          <p className="muted small">
            The studio checks each recording for consistency and overlap with other directions, then asks for fresh validation attempts before saving. Match confidence is a similarity score, not a probability.
          </p>
        </Card>
        <Card
          title="Forward Run Lab"
          actions={
            <a className="button secondary" href="/game">
              Open Forward Run Lab
            </a>
          }
        >
          <p>A local test track for movement, head steering and aiming before trying a real game.</p>
          <p className="muted small">Alternating ankle lifts start forward movement. Standing still or losing tracking stops it.</p>
        </Card>
      </div>
    </>
  );
}
