import { Delaunay } from "d3-delaunay";
import type { FaceLandmarker } from "@mediapipe/tasks-vision";

// Pinned to the installed package so the wasm matches its JavaScript.
const WASM = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.4.0/wasm";
const MODEL =
  "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task";

// A sparse set of MediaPipe face-mesh landmarks (of 468): every other point of the face outline, then brows,
// eyes, nose, mouth and cheeks. Triangulated, they make the low-poly mesh drawn over the photo.
const OUTLINE = [10, 297, 284, 389, 454, 361, 397, 379, 400, 152, 176, 150, 172, 132, 234, 162, 54, 67];
const FEATURES = [
  70, 105, 107, 336, 334, 300, // brows
  33, 133, 159, 145, 362, 263, 386, 374, // eyes
  168, 6, 4, 98, 327, // nose
  61, 291, 0, 17, // mouth
  50, 280, 205, 425, 151, // cheeks, forehead
];
const POINTS = [...OUTLINE, ...FEATURES];

const MAX_SIDE = 640; // what the chat shows; small enough to keep with the conversation
const LINE = "#facc15";

let landmarker: Promise<FaceLandmarker> | null = null;

function load(): Promise<FaceLandmarker> {
  landmarker ??= import("@mediapipe/tasks-vision").then(async ({ FaceLandmarker, FilesetResolver }) => {
    const fileset = await FilesetResolver.forVisionTasks(WASM);
    return quiet(() =>
      FaceLandmarker.createFromOptions(fileset, {
        baseOptions: { modelAssetPath: MODEL },
        runningMode: "IMAGE",
        numFaces: 2,
      }),
    );
  });
  landmarker.catch(() => (landmarker = null)); // a failed download is retried next time
  return landmarker;
}

/** The photo with a face mesh drawn on it, as a JPEG data URL. Without a detectable face (or if the model cannot
 * load) it is the plain photo: the server still decides whether there is one face. */
export async function annotate(photo: ImageBitmap): Promise<string> {
  const scale = Math.min(1, MAX_SIDE / Math.max(photo.width, photo.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(photo.width * scale);
  canvas.height = Math.round(photo.height * scale);
  const g = canvas.getContext("2d")!;
  g.drawImage(photo, 0, 0, canvas.width, canvas.height);

  const face = await load()
    .then((l) => quiet(() => l.detect(canvas).faceLandmarks))
    .catch(() => []);
  if (face.length === 1) drawMesh(g, face[0], canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", 0.85);
}

/** Runs `fn` with MediaPipe's "INFO: ..." start-up logs dropped: its wasm writes them to console.error, which
 * would show up as errors. Real errors still go through. */
async function quiet<T>(fn: () => T | Promise<T>): Promise<T> {
  const error = console.error;
  console.error = (...args: unknown[]) => {
    if (!(typeof args[0] === "string" && args[0].startsWith("INFO:"))) error(...args);
  };
  try {
    return await fn();
  } finally {
    console.error = error;
  }
}

function drawMesh(g: CanvasRenderingContext2D, marks: { x: number; y: number }[], w: number, h: number) {
  const pts = POINTS.map((i) => [marks[i].x * w, marks[i].y * h] as [number, number]);
  const xs = pts.map(([x]) => x);
  const unit = Math.max(1, (Math.max(...xs) - Math.min(...xs)) / 160); // lines and markers follow the face's size
  g.strokeStyle = LINE;
  g.lineWidth = unit;
  g.beginPath();
  Delaunay.from(pts).render(g); // every triangle edge, once
  g.stroke();
  const s = 3.5 * unit;
  g.lineWidth = unit * 1.2;
  for (const [x, y] of pts) g.strokeRect(x - s / 2, y - s / 2, s, s);
}
