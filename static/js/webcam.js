// Visitor photo capture. Before a capture is accepted, the frame is run
// through face-api.js (loaded via <script> in checkin.html) to:
//   1. confirm a face is present,
//   2. measure how tilted the head is (roll -- ear-to-shoulder lean) using
//      the eye landmarks, and auto-rotate the shot to level it,
//   3. confirm the (now-leveled) face is roughly front-facing (not turned
//      to the side), using facial landmarks, and
//   4. auto-crop the leveled shot to a passport-photo-style framing around
//      the detected face box.
// All of this runs entirely in the browser -- no frame data is sent
// anywhere for any of these checks.

const video = document.getElementById("video");
const canvas = document.getElementById("canvas");
const preview = document.getElementById("preview");
const captureBtn = document.getElementById("capture-btn");
const retakeBtn = document.getElementById("retake-btn");
const photoDataInput = document.getElementById("photo_data");
const submitBtn = document.getElementById("submit-btn");
const faceStatus = document.getElementById("face-status");

// Model files and the face-api.js library itself are served from this
// app's own /static/ folder (see static/lib/ and static/models/) rather
// than a public CDN, so face detection keeps working even if the kiosk
// has no internet access.
//
// The base URL comes from window.FACE_MODEL_BASE_URL, set by checkin.html
// via Flask's url_for() -- NOT hardcoded here as a plain "/static/models"
// string, because that would silently break on a subfolder deployment
// (e.g. https://host/visitor/): the browser would request
// https://host/static/models/... instead of
// https://host/visitor/static/models/..., a path Apache doesn't proxy
// anywhere near this app. Since browsers' fetch() has no built-in
// timeout, a request like that failing to resolve cleanly can hang
// indefinitely rather than erroring out -- which looks exactly like
// "Checking for a face..." freezing forever, even though the actual
// face-detection code was never the slow part. The "/static/models"
// fallback below only applies if that global is somehow missing (e.g.
// this script is reused outside checkin.html's own template).
//
// If you'd rather pull the models from jsdelivr instead (e.g. to pick up
// updates without re-bundling), swap this constant for
// "https://cdn.jsdelivr.net/gh/justadudewhohacks/face-api.js-models@master"
// and point the <script> tag for face-api.min.js in checkin.html at
// "https://cdn.jsdelivr.net/npm/face-api.js@0.22.2/dist/face-api.min.js".
const FACE_MODEL_BASE_URL = window.FACE_MODEL_BASE_URL || "/static/models";
const FACE_DETECT_OPTIONS_INPUT_SIZE = 224;
const FACE_DETECT_SCORE_THRESHOLD = 0.5;

// How front-facing a detected face must be to pass. Computed as the ratio
// of the shorter to the longer horizontal distance from the nose tip to
// each side of the jawline -- 1.0 is perfectly symmetric (dead-on), values
// drop toward 0 as the head turns further to one side. 0.6 allows a modest,
// natural amount of turn while still rejecting clear side profiles. This
// runs on the already-leveled image, so a tilted (but not turned) head
// doesn't get penalized here -- that's handled by the roll correction
// below instead.
const FRONT_FACING_MIN_RATIO = 0.6;

// A tilted head (roll -- leaning ear toward shoulder) is corrected by
// rotating the captured frame, rather than rejected. Below
// ROTATE_MIN_DEGREES the head is treated as already level and rotation is
// skipped (avoids a pointless quality loss + extra detection pass for
// shots that don't need it). Beyond ROTATE_MAX_DEGREES the tilt is
// treated as too extreme to auto-correct reliably (more likely a bad
// landmark read than a real pose), so it's left uncorrected rather than
// risking a nonsensical rotation.
const ROTATE_MIN_DEGREES = 3;
const ROTATE_MAX_DEGREES = 45;

// Passport-photo crop settings. Defaults approximate a generic 35x45mm ID
// photo: face (crown-to-chin) filling roughly half the frame height, with
// a bit more room below the chin than above the crown for shoulders.
const PASSPORT_ASPECT = 35 / 45; // width / height
const PASSPORT_FACE_HEIGHT_RATIO = 0.55; // face height as a fraction of crop height
const PASSPORT_TOP_MARGIN_RATIO = 0.12; // fraction of crop height reserved above the crown
const PASSPORT_OUTPUT_WIDTH = 413;
const PASSPORT_OUTPUT_HEIGHT = 531;

let stream = null;
let faceModelsReady = null; // Promise, set once loading starts
let faceDetectorFailed = false; // no face-presence check possible at all
let landmarksFailed = false; // presence check still works, but no roll/front-facing check

// Bounds how long model loading (and per-frame detection) is allowed to
// take before giving up and failing open, rather than letting a hung
// network request (browsers' fetch() has no built-in timeout) freeze the
// "Checking for a face…" status indefinitely. A misconfigured URL or a
// genuinely unreachable server are the two ways this has actually bitten
// real deployments -- this is a backstop for any other way it could
// happen, not a substitute for getting the URL right in the first place.
const MODEL_LOAD_TIMEOUT_MS = 10000;

function withTimeout(promise, ms, label) {
    return Promise.race([
        promise,
        new Promise((_, reject) =>
            setTimeout(() => reject(new Error(`${label} timed out after ${ms}ms`)), ms)
        ),
    ]);
}

function setFaceStatus(message, kind) {
    if (!faceStatus) return;
    faceStatus.textContent = message || "";
    faceStatus.className = "field-error" + (kind === "info" ? " field-info" : "");
}

async function loadFaceModels() {
    if (typeof faceapi === "undefined") {
        faceDetectorFailed = true;
        landmarksFailed = true;
        setFaceStatus(
            "Face detection library failed to load. Photos will be accepted without any face check, tilt correction, or auto-crop.",
            "info"
        );
        return;
    }

    setFaceStatus("Loading face detection…", "info");

    try {
        await withTimeout(
            faceapi.nets.tinyFaceDetector.loadFromUri(FACE_MODEL_BASE_URL + "/tiny_face_detector"),
            MODEL_LOAD_TIMEOUT_MS,
            "tiny_face_detector model load"
        );
    } catch (err) {
        faceDetectorFailed = true;
        landmarksFailed = true;
        console.error("Face detector model load failed:", err);
        setFaceStatus(
            "Face detection models could not be loaded. Photos will be accepted without any face check, tilt correction, or auto-crop.",
            "info"
        );
        return;
    }

    try {
        await withTimeout(
            faceapi.nets.faceLandmark68TinyNet.loadFromUri(FACE_MODEL_BASE_URL + "/face_landmark_68_tiny"),
            MODEL_LOAD_TIMEOUT_MS,
            "face_landmark_68_tiny model load"
        );
        setFaceStatus("");
    } catch (err) {
        landmarksFailed = true;
        console.error("Face landmark model load failed:", err);
        setFaceStatus(
            "Tilt correction and front-facing check could not be loaded. A face will still be required, but its pose won't be checked or corrected.",
            "info"
        );
    }
}

async function startCamera() {
    try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user" } });
        video.srcObject = stream;
    } catch (err) {
        alert("Could not access the camera. Please allow camera access and reload the page.");
        console.error(err);
    }
}

function eyeCentroid(points) {
    const sum = points.reduce((acc, p) => ({ x: acc.x + p.x, y: acc.y + p.y }), { x: 0, y: 0 });
    return { x: sum.x / points.length, y: sum.y / points.length };
}

function computeRollRadians(landmarks) {
    // Angle (radians) of the line between the two eye centroids, relative
    // to horizontal. Ordered by x-position (not anatomical left/right) so
    // the sign is consistent regardless of face-api's labeling.
    const eyeA = eyeCentroid(landmarks.getLeftEye());
    const eyeB = eyeCentroid(landmarks.getRightEye());
    const [p1, p2] = eyeA.x <= eyeB.x ? [eyeA, eyeB] : [eyeB, eyeA];
    return Math.atan2(p2.y - p1.y, p2.x - p1.x);
}

function rotateCanvasToLevel(sourceCanvas, rollRadians) {
    // Rotates the whole frame by -rollRadians around its center, which
    // levels a line that was measured at rollRadians from horizontal (see
    // computeRollRadians). Corners exposed by the rotation are filled
    // white rather than left transparent.
    const w = sourceCanvas.width;
    const h = sourceCanvas.height;

    const outputCanvas = document.createElement("canvas");
    outputCanvas.width = w;
    outputCanvas.height = h;

    const ctx = outputCanvas.getContext("2d");
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, w, h);
    ctx.translate(w / 2, h / 2);
    ctx.rotate(-rollRadians);
    ctx.drawImage(sourceCanvas, -w / 2, -h / 2);

    return outputCanvas;
}

function frontFacingRatio(landmarks) {
    const jaw = landmarks.getJawOutline(); // 17 points, left-to-right across the frame
    const nose = landmarks.getNose(); // 9 points; index 6 is the bottom-center nose tip

    const noseX = nose[6].x;
    const leftDist = noseX - jaw[0].x;
    const rightDist = jaw[16].x - noseX;

    const shorter = Math.min(leftDist, rightDist);
    const longer = Math.max(leftDist, rightDist);
    if (longer <= 0) return 0;
    return Math.max(0, shorter / longer);
}

async function detectFace(sourceCanvas) {
    // Returns:
    //   - null: detector unavailable, caller should skip all checks
    //   - false: detector ran, no face found
    //   - { box, landmarks } : face found; landmarks is null if the
    //     landmark model wasn't available, in which case skip the
    //     tilt-correction/front-facing checks but still crop/proceed.
    if (faceDetectorFailed) return null;
    if (faceModelsReady) {
        await faceModelsReady;
    }
    if (faceDetectorFailed || typeof faceapi === "undefined") return null;

    try {
        const options = new faceapi.TinyFaceDetectorOptions({
            inputSize: FACE_DETECT_OPTIONS_INPUT_SIZE,
            scoreThreshold: FACE_DETECT_SCORE_THRESHOLD,
        });

        if (!landmarksFailed) {
            const detection = await withTimeout(
                faceapi.detectSingleFace(sourceCanvas, options).withFaceLandmarks(true),
                MODEL_LOAD_TIMEOUT_MS,
                "face detection"
            );
            if (!detection) return false;
            return { box: detection.detection.box, landmarks: detection.landmarks };
        }

        const detection = await withTimeout(
            faceapi.detectSingleFace(sourceCanvas, options),
            MODEL_LOAD_TIMEOUT_MS,
            "face detection"
        );
        if (!detection) return false;
        return { box: detection.box, landmarks: null };
    } catch (err) {
        console.error("Face detection error:", err);
        return null;
    }
}

function cropToPassportPhoto(sourceCanvas, box) {
    // box: { x, y, width, height } of the detected face, in sourceCanvas
    // pixel coordinates. Returns a new canvas of fixed passport-photo size
    // containing the cropped, framed shot.
    const srcW = sourceCanvas.width;
    const srcH = sourceCanvas.height;

    let cropHeight = box.height / PASSPORT_FACE_HEIGHT_RATIO;
    let cropWidth = cropHeight * PASSPORT_ASPECT;

    // If the ideal crop would be bigger than the actual frame (face very
    // close to camera / frame very small), shrink it to fit rather than
    // reading outside the source image.
    if (cropHeight > srcH) {
        cropHeight = srcH;
        cropWidth = cropHeight * PASSPORT_ASPECT;
    }
    if (cropWidth > srcW) {
        cropWidth = srcW;
        cropHeight = cropWidth / PASSPORT_ASPECT;
    }

    const faceCenterX = box.x + box.width / 2;
    let cropX = faceCenterX - cropWidth / 2;
    let cropY = box.y - cropHeight * PASSPORT_TOP_MARGIN_RATIO;

    cropX = Math.max(0, Math.min(cropX, srcW - cropWidth));
    cropY = Math.max(0, Math.min(cropY, srcH - cropHeight));

    const outputCanvas = document.createElement("canvas");
    outputCanvas.width = PASSPORT_OUTPUT_WIDTH;
    outputCanvas.height = PASSPORT_OUTPUT_HEIGHT;
    outputCanvas
        .getContext("2d")
        .drawImage(
            sourceCanvas,
            cropX, cropY, cropWidth, cropHeight,
            0, 0, PASSPORT_OUTPUT_WIDTH, PASSPORT_OUTPUT_HEIGHT
        );
    return outputCanvas;
}

captureBtn.addEventListener("click", async () => {
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);

    captureBtn.disabled = true;
    setFaceStatus("Checking for a face…", "info");

    let result = await detectFace(canvas);

    if (result === false) {
        captureBtn.disabled = false;
        setFaceStatus("No face detected in that photo. Please face the camera and try again.");
        return;
    }

    let workingCanvas = canvas;

    if (result !== null && result.landmarks) {
        const rollRadians = computeRollRadians(result.landmarks);
        const rollDegrees = Math.abs(rollRadians * (180 / Math.PI));

        if (rollDegrees >= ROTATE_MIN_DEGREES && rollDegrees <= ROTATE_MAX_DEGREES) {
            setFaceStatus("Straightening photo…", "info");
            const leveledCanvas = rotateCanvasToLevel(canvas, rollRadians);
            const leveledResult = await detectFace(leveledCanvas);

            if (leveledResult && leveledResult !== false) {
                // Use the leveled frame + its freshly-detected box/landmarks
                // for everything from here on.
                workingCanvas = leveledCanvas;
                result = leveledResult;
            }
            // If re-detection on the leveled frame failed for some reason,
            // fall back to the original unrotated canvas + result rather
            // than risk cropping around a stale box.
        }
    }

    captureBtn.disabled = false;

    let outputCanvas = workingCanvas;

    if (result === null) {
        // Detector unavailable -- proceed with the uncropped frame; the
        // info message set by loadFaceModels() already explains why.
    } else {
        const { box, landmarks } = result;

        if (landmarks) {
            const ratio = frontFacingRatio(landmarks);
            if (ratio < FRONT_FACING_MIN_RATIO) {
                setFaceStatus("Please face the camera directly (don't turn to the side) and try again.");
                return;
            }
        }

        setFaceStatus("");
        outputCanvas = cropToPassportPhoto(workingCanvas, box);
    }

    const dataUrl = outputCanvas.toDataURL("image/png");

    photoDataInput.value = dataUrl;
    preview.src = dataUrl;

    video.style.display = "none";
    preview.style.display = "block";
    captureBtn.style.display = "none";
    retakeBtn.style.display = "inline-block";

    submitBtn.disabled = false;
    submitBtn.textContent = "Check In";
});

retakeBtn.addEventListener("click", () => {
    photoDataInput.value = "";
    video.style.display = "block";
    preview.style.display = "none";
    captureBtn.style.display = "inline-block";
    retakeBtn.style.display = "none";
    setFaceStatus("");

    submitBtn.disabled = true;
    submitBtn.textContent = "Take photo to enable check-in";
});

startCamera();
faceModelsReady = loadFaceModels();
