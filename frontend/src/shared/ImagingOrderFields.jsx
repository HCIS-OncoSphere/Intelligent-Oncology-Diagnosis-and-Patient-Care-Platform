// Shared imaging order controls: Modality dropdown, multi-select Body Part dropdown,
// and repeatable scan rows so a clinician can order multiple modalities/regions in one submit.
import { useState } from "react";
import { Icon } from "./Icon.jsx";
import "./order-imaging.css";

export const MODALITIES = [
  ["CT", "CT"],
  ["MR", "MRI"],
  ["PT", "PET"],
  ["CR", "X-ray"],
  ["US", "Ultrasound"],
  ["OT", "Other"],
];

export const BODY_PARTS = [
  "Chest",
  "Abdomen",
  "Pelvis",
  "Brain",
  "Head & Neck",
  "Spine",
  "Breast",
  "Liver",
  "Pancreas",
  "Whole Body",
  "Extremities",
];

const OTHER_SENTINEL = "__other__";

export function parseBodyParts(value) {
  if (Array.isArray(value)) return value.map((v) => String(v).trim()).filter(Boolean);
  return String(value || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

export function joinBodyParts(parts) {
  return parseBodyParts(parts).join(", ");
}

export function makeDefaultItem(existing = [], initial = null) {
  if (initial) {
    return {
      modality: initial.modality || "CT",
      bodyParts: parseBodyParts(initial.body_part || initial.bodyParts || ""),
    };
  }
  const used = new Set(existing.map((i) => i.modality));
  const nextModality = MODALITIES.find(([code]) => !used.has(code))?.[0] || "CT";
  return { modality: nextModality, bodyParts: [] };
}

export function validateImagingItems(items) {
  if (!items.length) return "Add at least one imaging scan.";
  for (let i = 0; i < items.length; i += 1) {
    const joined = joinBodyParts(items[i].bodyParts);
    if (!joined) {
      return items.length > 1
        ? `Select at least one body part for scan #${i + 1}.`
        : "Select at least one body part.";
    }
    if (joined.length > 100) {
      return `Body parts for scan #${i + 1} exceed 100 characters — split into a second scan.`;
    }
  }
  return null;
}

/** Dropdown to pick one or multiple body parts (rendered as removable pills) + optional custom entry. */
export function BodyPartPicker({ values = [], onChange, disabled = false, label = "Body part(s)" }) {
  const [addingCustom, setAddingCustom] = useState(false);
  const [customText, setCustomText] = useState("");

  const available = BODY_PARTS.filter(
    (p) => !values.some((v) => v.toLowerCase() === p.toLowerCase()),
  );

  const addPart = (part) => {
    const clean = part.trim();
    if (!clean) return;
    if (values.some((v) => v.toLowerCase() === clean.toLowerCase())) return;
    onChange([...values, clean]);
  };

  const removePart = (part) => {
    onChange(values.filter((v) => v !== part));
  };

  const handleSelect = (e) => {
    const val = e.target.value;
    if (!val) return;
    if (val === OTHER_SENTINEL) {
      setAddingCustom(true);
      return;
    }
    addPart(val);
  };

  const commitCustom = () => {
    if (customText.trim()) addPart(customText);
    setCustomText("");
    setAddingCustom(false);
  };

  return (
    <div className="oi-bp-wrap">
      <label>
        {label}
        <select value="" onChange={handleSelect} disabled={disabled}>
          <option value="">
            {values.length ? "Add another body part…" : "Select body part…"}
          </option>
          {available.map((part) => (
            <option key={part} value={part}>{part}</option>
          ))}
          <option value={OTHER_SENTINEL}>Other (custom)…</option>
        </select>
      </label>

      {addingCustom && (
        <div className="oi-custom-row">
          <input
            type="text"
            placeholder="Enter body part (e.g. Thyroid)"
            value={customText}
            onChange={(e) => setCustomText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") { e.preventDefault(); commitCustom(); }
              if (e.key === "Escape") { setAddingCustom(false); setCustomText(""); }
            }}
            maxLength={50}
            disabled={disabled}
            autoFocus
          />
          <button type="button" className="sm primary" onClick={commitCustom} disabled={disabled || !customText.trim()}>
            Add
          </button>
          <button type="button" className="sm ghost" onClick={() => { setAddingCustom(false); setCustomText(""); }} disabled={disabled}>
            Cancel
          </button>
        </div>
      )}

      {values.length > 0 && (
        <div className="oi-selected-pills" aria-label="Selected body parts">
          {values.map((part) => (
            <span key={part} className="oi-selected-pill">
              <span>{part}</span>
              <button
                type="button"
                onClick={() => removePart(part)}
                disabled={disabled}
                aria-label={`Remove ${part}`}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

/** Repeatable Modality + BodyPartPicker rows so a clinician can order 1 or more scans/modalities at once. */
export function ImagingItemsEditor({ items, onChange, disabled = false }) {
  const updateItem = (idx, patch) => {
    onChange(items.map((it, i) => (i === idx ? { ...it, ...patch } : it)));
  };
  const removeItem = (idx) => {
    if (items.length <= 1) return;
    onChange(items.filter((_, i) => i !== idx));
  };
  const addItem = () => {
    onChange([...items, makeDefaultItem(items)]);
  };

  return (
    <div className="oi-items">
      {items.map((item, idx) => (
        <div key={idx} className="oi-item">
          {items.length > 1 && (
            <div className="oi-item-head">
              <strong>Scan #{idx + 1}</strong>
              <button
                type="button"
                className="sm ghost"
                onClick={() => removeItem(idx)}
                disabled={disabled}
                aria-label={`Remove scan #${idx + 1}`}
              >
                <Icon name="x" size={14} /> Remove
              </button>
            </div>
          )}
          <div className="grid-2 oi-item-grid">
            <label>
              Modality
              <select
                value={item.modality}
                onChange={(e) => updateItem(idx, { modality: e.target.value })}
                disabled={disabled}
              >
                {MODALITIES.map(([val, lbl]) => <option key={val} value={val}>{lbl}</option>)}
              </select>
            </label>
            <BodyPartPicker
              values={item.bodyParts}
              onChange={(bodyParts) => updateItem(idx, { bodyParts })}
              disabled={disabled}
            />
          </div>
        </div>
      ))}

      <button type="button" className="sm oi-add-scan" onClick={addItem} disabled={disabled}>
        + Add another modality / scan
      </button>
    </div>
  );
}
