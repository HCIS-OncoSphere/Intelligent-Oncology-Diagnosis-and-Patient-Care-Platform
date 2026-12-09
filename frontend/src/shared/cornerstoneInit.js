import {
  init as coreInit,
  volumeLoader,
  cornerstoneStreamingImageVolumeLoader,
} from "@cornerstonejs/core";
import dicomImageLoader from "@cornerstonejs/dicom-image-loader";
import {
  init as toolsInit,
  addTool,
  WindowLevelTool,
  ZoomTool,
  PanTool,
  PlanarRotateTool,
  StackScrollTool,
  LengthTool,
  BidirectionalTool,
  AngleTool,
  EllipticalROITool,
  RectangleROITool,
  ArrowAnnotateTool,
  ProbeTool,
  EraserTool,
  CrosshairsTool,
  TrackballRotateTool,
  OrientationMarkerTool,
} from "@cornerstonejs/tools";
import { api as dicomwebApi } from "dicomweb-client";

let initPromise = null;

/**
 * Initialize Cornerstone3D core, volume loader, DICOM image loader (with JWT auth), and tools once.
 */
export function ensureCornerstoneInit() {
  if (!initPromise) {
    initPromise = (async () => {
      await coreInit();
      volumeLoader.registerUnknownVolumeLoader(cornerstoneStreamingImageVolumeLoader);
      volumeLoader.registerVolumeLoader(
        "cornerstoneStreamingImageVolume",
        cornerstoneStreamingImageVolumeLoader
      );
      dicomImageLoader.init({
        beforeSend: (xhr) => {
          const token = localStorage.getItem("access");
          if (token) {
            xhr.setRequestHeader("Authorization", `Bearer ${token}`);
          }
        },
      });
      await toolsInit();
      addTool(WindowLevelTool);
      addTool(ZoomTool);
      addTool(PanTool);
      addTool(PlanarRotateTool);
      addTool(StackScrollTool);
      addTool(LengthTool);
      addTool(BidirectionalTool);
      addTool(AngleTool);
      addTool(EllipticalROITool);
      addTool(RectangleROITool);
      addTool(ArrowAnnotateTool);
      addTool(ProbeTool);
      addTool(EraserTool);
      addTool(CrosshairsTool);
      addTool(TrackballRotateTool);
      addTool(OrientationMarkerTool);
    })();
  }
  return initPromise;
}

function tagValue(instance, tag) {
  const entry = instance?.[tag];
  if (!entry || !Array.isArray(entry.Value) || entry.Value.length === 0) return null;
  return entry.Value[0];
}

/**
 * Fetch series metadata via DICOMweb QIDO-RS/WADO-RS and build sorted Cornerstone imageIds.
 */
export async function fetchSeriesImageIds({ dicomwebRoot, studyUid, seriesUid }) {
  const fullRoot = dicomwebRoot.startsWith("/")
    ? `${window.location.origin}${dicomwebRoot}`
    : dicomwebRoot;
  const token = localStorage.getItem("access");
  const client = new dicomwebApi.DICOMwebClient({
    url: fullRoot,
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });

  let targetSeriesUid = seriesUid;
  if (!targetSeriesUid) {
    const seriesList = await client.searchForSeries({ studyInstanceUID: studyUid });
    if (!seriesList || seriesList.length === 0) return [];
    targetSeriesUid = tagValue(seriesList[0], "0020000E");
  }
  if (!targetSeriesUid) return [];

  const instances = await client.retrieveSeriesMetadata({
    studyInstanceUID: studyUid,
    seriesInstanceUID: targetSeriesUid,
  });
  if (!instances || instances.length === 0) return [];

  const sorted = [...instances].sort((a, b) => {
    const posA = a?.["00200032"]?.Value;
    const posB = b?.["00200032"]?.Value;
    if (Array.isArray(posA) && posA.length >= 3 && Array.isArray(posB) && posB.length >= 3) {
      const dz = Number(posA[2]) - Number(posB[2]);
      if (Number.isFinite(dz) && dz !== 0) return dz;
    }
    const numA = Number(tagValue(a, "00200013") ?? 0);
    const numB = Number(tagValue(b, "00200013") ?? 0);
    return numA - numB;
  });

  const base = fullRoot.replace(/\/+$/, "");
  const imageIds = [];
  for (const instance of sorted) {
    const sopUid = tagValue(instance, "00080018");
    if (!sopUid) continue;
    const frames = Math.max(1, Number(tagValue(instance, "00280008") ?? 1));
    for (let f = 1; f <= frames; f++) {
      const imageId = `wadors:${base}/studies/${studyUid}/series/${targetSeriesUid}/instances/${sopUid}/frames/${f}`;
      dicomImageLoader.wadors.metaDataManager.add(imageId, instance);
      imageIds.push(imageId);
    }
  }
  return imageIds;
}
