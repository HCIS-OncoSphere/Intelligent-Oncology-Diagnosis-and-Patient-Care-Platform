import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api.js";
import { EmbeddedDicomViewer } from "../../shared/EmbeddedDicomViewer.jsx";
import { Msg, errorText } from "../../shared/ui.jsx";

function FullTabViewer({ me }) {
  const [params] = useSearchParams();
  const studyId = params.get("study");
  const [study, setStudy] = useState(null);
  const [err, setErr] = useState(null);

  useEffect(() => {
    if (!studyId) return;
    api(`/imaging/studies/${studyId}/`)
      .then((res) => {
        setStudy(res);
        document.title = `DICOM Viewer · ${res.modality} ${res.body_part || ""} · OncoSphere`;
      })
      .catch((e) => setErr({ ok: false, text: errorText(e) }));
  }, [studyId]);

  if (!studyId) {
    return (
      <div className="dv-fulltab-msg">
        <Msg m={{ ok: false, text: "No study ID specified." }} />
      </div>
    );
  }
  if (err) {
    return (
      <div className="dv-fulltab-msg">
        <Msg m={err} />
      </div>
    );
  }
  if (!study) {
    return <div className="dv-fulltab-msg">Loading study…</div>;
  }

  return (
    <div className="dv-fulltab">
      <EmbeddedDicomViewer
        study={study}
        readOnly={me.role === "patient"}
        fullScreen
      />
    </div>
  );
}

export default {
  id: "dicom-viewer",
  label: "DICOM Viewer",
  order: 99,
  nav: false,
  hero: false,
  chrome: false,
  roles: ["patient", "clinical", "admin"],
  Component: FullTabViewer,
};
