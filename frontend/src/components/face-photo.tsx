"use client";

import { Camera, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Spinner } from "@/components/ui/spinner";
import { api } from "@/lib/api";
import { annotate } from "@/lib/face-mesh";

const MAX_SIDE = 1024; // enough to judge a face's proportions, and keeps uploads small

/** The photo as a JPEG at most MAX_SIDE wide or tall, whatever format it came in. */
async function toJpeg(photo: ImageBitmap): Promise<Blob> {
  const scale = Math.min(1, MAX_SIDE / Math.max(photo.width, photo.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(photo.width * scale);
  canvas.height = Math.round(photo.height * scale);
  canvas.getContext("2d")!.drawImage(photo, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("Could not read the photo"))), "image/jpeg", 0.9),
  );
}

/** The current camera frame, mirrored like the preview the shopper saw. */
function frame(v: HTMLVideoElement): Promise<ImageBitmap> {
  const canvas = document.createElement("canvas");
  canvas.width = v.videoWidth;
  canvas.height = v.videoHeight;
  const g = canvas.getContext("2d")!;
  g.setTransform(-1, 0, 0, 1, canvas.width, 0);
  g.drawImage(v, 0, 0);
  return createImageBitmap(canvas);
}

/** What a face photo turns into: the chat message, and the photo with its face mesh for the chat to show. */
export type FaceScan = { message: string; image: string };

/** Camera button in the composer: take or upload a face photo; the face it reads is sent as a chat message. */
export function FacePhoto({ onFace, disabled }: { onFace: (scan: FaceScan) => void; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <button
        type="button"
        aria-label="Find frames from a face photo"
        title="Find frames from a face photo"
        disabled={disabled}
        onClick={() => setOpen(true)}
        className="flex size-9 shrink-0 items-center justify-center rounded-full text-lk-muted hover:bg-lk-bg-muted hover:text-lk-strong disabled:opacity-30"
      >
        <Camera className="size-4" />
      </button>
      <DialogContent className="gap-4 sm:max-w-md">
        {open && (
          <Capture
            onFace={(scan) => {
              setOpen(false);
              onFace(scan);
            }}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function Capture({ onFace }: { onFace: (scan: FaceScan) => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const file = useRef<HTMLInputElement>(null);
  // No camera API on an insecure origin or an old browser: upload only.
  const [camera, setCamera] = useState<"starting" | "on" | "off">(() => (navigator.mediaDevices ? "starting" : "off"));
  const [busy, setBusy] = useState(false);
  const [scanned, setScanned] = useState<string | null>(null); // the meshed photo, shown while the face is read
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let stream: MediaStream | null = null;
    let cancelled = false;
    if (!navigator.mediaDevices) return;
    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: "user" }, audio: false })
      .then((s) => {
        if (cancelled) return s.getTracks().forEach((t) => t.stop());
        stream = s;
        if (video.current) video.current.srcObject = s;
        setCamera("on");
      })
      .catch(() => !cancelled && setCamera("off"));
    return () => {
      cancelled = true;
      stream?.getTracks().forEach((t) => t.stop()); // the camera light goes off when the dialog closes
    };
  }, []);

  const submit = async (bitmap: Promise<ImageBitmap>) => {
    setBusy(true);
    setScanned(null);
    setError(null);
    try {
      const photo = await bitmap;
      const reading = api.face(await toJpeg(photo)); // the server reads the face while the mesh is drawn
      reading.catch(() => undefined); // awaited below; this only stops an early failure being reported as unhandled
      const image = await annotate(photo);
      setScanned(image); // shown while the server is still reading
      onFace({ message: (await reading).message, image });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setScanned(null);
      setBusy(false);
    }
  };

  const snap = () => {
    const v = video.current;
    if (v && v.videoWidth) void submit(frame(v));
  };

  const upload = (f: File | undefined) => {
    if (!f) return;
    void submit(
      createImageBitmap(f).catch(() => {
        throw new Error("I can't open that file. Please use a JPEG, PNG or WebP photo.");
      }),
    );
    if (file.current) file.current.value = ""; // picking the same file again still fires
  };

  return (
    <>
      <DialogHeader>
        <DialogTitle className="font-heading text-lg font-semibold text-lk-strong">Find frames for your face</DialogTitle>
        <DialogDescription className="text-xs text-lk-muted">
          Face the camera in good light. I map your face, suggest frames that suit it, and you can narrow them down in
          the chat. The photo stays in this conversation, visible only to you.
        </DialogDescription>
      </DialogHeader>

      <div className="relative flex aspect-[4/3] items-center justify-center overflow-hidden rounded-lg bg-lk-bg-muted">
        <video
          ref={video}
          autoPlay
          playsInline
          muted
          className={camera === "on" && !scanned ? "size-full -scale-x-100 object-cover" : "hidden"}
        />
        {scanned && (
          // eslint-disable-next-line @next/next/no-img-element -- a data URL made in the browser
          <img src={scanned} alt="Your face, mapped" className="size-full object-cover" />
        )}
        {camera === "starting" && <Spinner />}
        {camera === "off" && !scanned && (
          <p className="px-6 text-center text-sm text-lk-muted">
            The camera is not available. You can upload a photo instead.
          </p>
        )}
        {busy && !scanned && (
          <div className="absolute inset-0 flex items-center justify-center gap-2 bg-white/70 text-sm text-lk-ink">
            <Spinner /> Mapping your face
          </div>
        )}
      </div>

      {error && (
        <p role="alert" className="text-sm text-lk-red">
          {error}
        </p>
      )}

      <div className="flex gap-2">
        <Button className="flex-1 gap-2" disabled={camera !== "on" || busy} onClick={snap}>
          <Camera />
          Take photo
        </Button>
        <Button variant="outline" className="flex-1 gap-2" disabled={busy} onClick={() => file.current?.click()}>
          <Upload />
          Upload photo
        </Button>
        <input
          ref={file}
          type="file"
          accept="image/jpeg,image/png,image/webp"
          className="hidden"
          onChange={(e) => upload(e.target.files?.[0])}
        />
      </div>
    </>
  );
}
