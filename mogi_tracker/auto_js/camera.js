// Opens OBS's virtual camera for the Auto mode page.

const SIZE = { width: { ideal: 1920 }, height: { ideal: 1080 }, frameRate: { ideal: 30 } };

const start = (id) => navigator.mediaDevices.getUserMedia({ video: id ? { ...SIZE, deviceId: { exact: id } } : SIZE });
// Empty until the browser is allowed to use a camera, as they don't have names before that. OBSBOT makes webcams.
const obsCameras = async () => (await navigator.mediaDevices.enumerateDevices()).filter(({ kind, label }) => kind === "videoinput" && /obs(?!bot)/i.test(label));

// The first of these that works.
async function startAny(cameras) {
  let problem;
  for (const { deviceId } of cameras) {
    try {
      return await start(deviceId);
    } catch (error) {
      problem = error;
    }
  }
  throw problem;
}

// Gives the stream of the camera with this `id`. Without one, that's OBS's, or the browser's default camera if there's no OBS.
export async function openCamera(id) {
  if (id) return start(id);
  let cameras = await obsCameras();
  if (cameras.length) return startAny(cameras);
  // Asking for any camera is what makes the browser ask the player. It gives the default one, often a webcam, and that can't
  // be opened while OBS or Discord is using it. OBS's can be fine even then.
  let stream = null, problem;
  try {
    stream = await start();
  } catch (error) {
    if (error.name === "NotAllowedError") throw error;
    problem = error;
  }
  cameras = await obsCameras();
  if (!cameras.length) {
    if (problem) throw problem;
    return stream;
  }
  const opened = stream?.getVideoTracks()[0].getSettings().deviceId;
  if (cameras.some(({ deviceId }) => deviceId === opened)) return stream;
  stream?.getTracks().forEach((track) => track.stop());
  return startAny(cameras);
}
