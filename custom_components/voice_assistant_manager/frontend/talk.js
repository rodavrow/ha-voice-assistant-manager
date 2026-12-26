// SPDX-FileCopyrightText: 2026 rodavrow
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Talking to an assistant's avatar on the Voice Manager page (talk.py). The element covers
// the page with the avatar, opened as one LiveTalking stream through Home Assistant, and
// sends the microphone into Home Assistant's own voice pipeline for that assistant. The
// reply comes back on the avatar's stream, voice and lips together; the pipeline's own
// audio is never played.

const TALK_WS = "voice_assistant_manager/panel/talk";
// LiveTalking takes the whole offer at once, so the page waits for its candidates.
const GATHER_MS = 3000;
// How long the microphone's sound engine may take to start. A browser that wants a tap first
// never starts it.
const RESUME_MS = 700;
// The avatar has finished a reply when its sound has been this quiet for this long. A reply
// that never makes a sound is given up on after FIRST_SOUND_MS.
const QUIET_LEVEL = 0.01;
const QUIET_MS = 1200;
const FIRST_SOUND_MS = 15000;
const LEVEL_POLL_MS = 100;
// Where the choice to show the text is kept, on this device.
const CAPTIONS_KEY = "voice_assistant_manager.talk.captions";

// Hands the microphone's samples to the page, a block at a time.
const RECORDER = `
class VamTalkRecorder extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (channel && channel.length) this.port.postMessage(channel.slice(0));
    return true;
  }
}
registerProcessor("vam-talk-recorder", VamTalkRecorder);
`;

const STYLE = `
:host { position: fixed; inset: 0; z-index: 1000; display: block; background: #000; color: #fff;
  --zoom: 0.5; --shape: 1.7778;
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
video.avatar { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; background: #000; }
/* Held upright, the wide picture is cropped around its middle, where the character is. How far
   is the assistant's zoom: at 0 the whole picture shows between black bars (--shape is its
   width over its height), at 1 it fills the screen, and in between it grows from one to the other. */
@media (orientation: portrait) {
  video.avatar { object-fit: cover; object-position: center; inset: 50% 0 auto 0; transform: translateY(-50%);
    height: min(100%, calc(100vw / var(--shape) + (100% - 100vw / var(--shape)) * var(--zoom))); }
}
.top { position: absolute; z-index: 2; left: 12px; right: 12px; top: calc(12px + env(safe-area-inset-top, 0px));
  display: flex; align-items: center; gap: 12px; }
.name { flex: 1; font-size: 20px; text-shadow: 0 1px 4px #000; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
button { font: inherit; border: 0; cursor: pointer; }
.close, .captions { padding: 10px 18px; border-radius: 999px; background: rgba(255, 255, 255, 0.9); color: #000; font-size: 16px; }
.captions { padding: 10px 14px; font-weight: 600; letter-spacing: 0.04em; }
.captions[aria-pressed="false"] { background: rgba(0, 0, 0, 0.55); color: #fff; outline: 1px solid rgba(255, 255, 255, 0.6); text-decoration: line-through; }
.said[hidden] { display: none; }
.bottom { position: absolute; z-index: 2; left: 0; right: 0; bottom: calc(18px + env(safe-area-inset-bottom, 0px));
  display: grid; justify-items: center; gap: 12px; padding: 0 16px; }
.said { max-width: 60ch; padding: 8px 14px; border-radius: 12px; background: rgba(0, 0, 0, 0.6); font-size: 16px; line-height: 1.35; text-align: center; }
.said:empty { display: none; }
.said .you { opacity: 0.75; }
.status { font-size: 15px; text-shadow: 0 1px 4px #000; text-align: center; }
.status.bad { padding: 8px 14px; border-radius: 12px; background: rgba(160, 20, 20, 0.85); text-shadow: none; }
.mic { width: 76px; height: 76px; border-radius: 50%; background: #fff; color: #000; display: grid; place-items: center; }
.mic svg { width: 34px; height: 34px; fill: currentColor; }
.mic[data-state="listening"] { background: #d93025; color: #fff; animation: pulse 1.2s ease-in-out infinite; }
.mic:disabled { opacity: 0.45; cursor: default; }
.buttons { display: flex; align-items: center; justify-content: center; gap: 22px; }
.shoot { width: 54px; height: 54px; border-radius: 50%; background: rgba(255, 255, 255, 0.9); color: #000; display: grid;
  place-items: center; align-content: center; gap: 1px; font-size: 11px; font-weight: 600; }
.shoot svg { width: 22px; height: 22px; fill: currentColor; }
.shoot:disabled { opacity: 0.45; cursor: default; }
.shoot[hidden], .chip[hidden], .finder[hidden] { display: none; }
.chip { display: flex; align-items: center; gap: 8px; padding: 4px 6px 4px 4px; border-radius: 12px; background: rgba(0, 0, 0, 0.6); }
.chip img, .said img { width: 44px; height: 44px; border-radius: 8px; object-fit: cover; display: block; }
.said img { margin: 0 auto 6px; }
.chip button { width: 30px; height: 30px; border-radius: 50%; background: rgba(255, 255, 255, 0.9); color: #000; font-size: 16px; line-height: 1; }
.finder { position: absolute; z-index: 3; inset: 0; background: #000; }
.finder video { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }
.finder video.mirrored { transform: scaleX(-1); }
.finder .note { position: absolute; left: 16px; right: 16px; top: 40%; text-align: center; font-size: 16px; }
.finder .bar { position: absolute; left: 0; right: 0; bottom: calc(18px + env(safe-area-inset-bottom, 0px));
  display: flex; align-items: center; justify-content: space-around; padding: 0 16px; }
.finder .bar button { padding: 10px 16px; border-radius: 999px; background: rgba(255, 255, 255, 0.9); color: #000; font-size: 16px; }
.finder .bar .shutter { width: 76px; height: 76px; padding: 0; border-radius: 50%; background: #fff; outline: 4px solid rgba(255, 255, 255, 0.5); outline-offset: 3px; }
.finder .bar .shutter:disabled { opacity: 0.45; }
@keyframes pulse { 50% { transform: scale(1.08); } }
@media (prefers-reduced-motion: reduce) { .mic[data-state="listening"] { animation: none; } }
`;

const MIC_ICON = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 14a3 3 0 0 0 3-3V5a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2z"/></svg>`;

const CAMERA_ICON = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 3 7.2 5H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-3.2L15 3H9zm3 15a5 5 0 1 1 0-10 5 5 0 0 1 0 10zm0-2a3 3 0 1 0 0-6 3 3 0 0 0 0 6z"/></svg>`;

// A photo for the assistant to be asked about (photo.py). It is shrunk here before it is sent.
const PHOTO_EDGE = 1280;
const PHOTO_QUALITY = 0.8;
// Where the last camera choice is not needed: each button opens its own camera.
const CAMERAS = { me: "user", this: "environment" };

const TEXTS = {
  close: "Close",
  captions: "CC",
  captions_label: "Show what was said as text",
  speak: "Speak to the assistant",
  send: "Done speaking: send it",
  connecting: "Connecting to the avatar…",
  ready: "Tap the microphone and speak.",
  listening: "Listening… Tap the microphone when you have finished.",
  thinking: "Thinking…",
  speaking: "",
  not_heard: "I did not hear anything. Tap the microphone and try again.",
  no_microphone: "The microphone cannot be used here. Open Home Assistant over https or in its app, and allow the microphone.",
  lost: "The avatar's stream was lost. Close this and try again.",
  failed: "That did not work: {reason}",
  me: "Me",
  me_label: "Take a photo of yourself to ask about",
  this: "This",
  this_label: "Take a photo of what is in front of you to ask about",
  camera: "",
  shutter: "Take the photo",
  cancel: "Cancel",
  choose: "Choose a picture",
  no_camera: "The camera cannot be used here. Choose a picture, or allow the camera for Home Assistant.",
  photo_ready: "Photo ready. Tap the microphone and ask about it.",
  photo_remove: "Remove the photo",
  photo_sending: "Sending the photo…",
  photo_failed: "The photo could not be sent: {reason}",
  looking: "Looking at the photo…",
};

function reason(err) {
  if (!err) return "";
  if (typeof err === "string") return err;
  return err.message || err.code || String(err);
}

class VamTalk extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._entryId = "";
    this._pipeline = "";
    this._pc = null;
    this._closed = false;
    // idle: a tap starts listening. listening (once the run is under way): a tap sends what
    // was said. thinking, speaking: the microphone may not be tapped.
    this._state = "connecting";
    this._conversationId = null;
    this._run = null; // the pipeline run under way: { unsubscribe, handler, ended }
    this._mic = null; // { stream, context, node } once the microphone was opened
    this._levels = null; // { context, analyser, data } listening to the avatar's own sound
    this._ws = TALK_WS;
    this._closing = {}; // what more the server is told when this closes
    // Photos: whether one can be shown to this assistant at all (the server says so when the
    // talk opens), the camera while the viewfinder is open, and the photo that waits to be
    // asked about: { url } of its thumbnail.
    this._photoReady = false;
    this._camera = null;
    this._photo = null;
    this._shownPhoto = null; // the thumbnail in the caption of the turn that used a photo
    this._unmuting = null; // the try at playing with sound under way, see _unmute
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>
      <video class="avatar" autoplay playsinline></video>
      <div class="top"><div class="name"></div><button class="captions" type="button"></button><button class="close" type="button"></button></div>
      <div class="bottom">
        <div class="said" aria-live="polite"></div>
        <div class="chip" hidden><img alt=""><button type="button">\u2715</button></div>
        <div class="status" role="status"></div>
        <div class="buttons">
          <button class="shoot" type="button" data-camera="me" hidden disabled>${CAMERA_ICON}<span></span></button>
          <button class="mic" type="button" disabled>${MIC_ICON}</button>
          <button class="shoot" type="button" data-camera="this" hidden disabled>${CAMERA_ICON}<span></span></button>
        </div>
      </div>
      <div class="finder" hidden>
        <video autoplay playsinline muted></video>
        <div class="note" role="status"></div>
        <div class="bar"><button class="cancel" type="button"></button><button class="shutter" type="button"></button><button class="choose" type="button"></button></div>
        <input type="file" accept="image/*" hidden>
      </div>`;
    const root = this.shadowRoot;
    this._video = root.querySelector("video");
    // The picture's own shape, for the upright zoom, once the stream tells it.
    this._video.addEventListener("resize", () => {
      const { videoWidth, videoHeight } = this._video;
      if (videoWidth && videoHeight) this.style.setProperty("--shape", String(videoWidth / videoHeight));
    });
    this._name = root.querySelector(".name");
    this._said = root.querySelector(".said");
    this._status = root.querySelector(".status");
    this._micButton = root.querySelector(".mic");
    this._closeButton = root.querySelector(".close");
    this._closeButton.textContent = TEXTS.close;
    this._closeButton.addEventListener("click", () => this.close());
    this._captionsButton = root.querySelector(".captions");
    this._captionsButton.textContent = TEXTS.captions;
    this._captionsButton.setAttribute("aria-label", TEXTS.captions_label);
    this._captionsButton.addEventListener("click", () => this._setCaptions(!this._captions, true));
    this._setCaptions(this._savedCaptions(), false);
    this._micButton.setAttribute("aria-label", TEXTS.speak);
    this._micButton.addEventListener("click", () => this._tap());
    this._shootButtons = [...root.querySelectorAll(".shoot")];
    for (const button of this._shootButtons) {
      const which = button.dataset.camera;
      button.querySelector("span").textContent = TEXTS[which];
      button.setAttribute("aria-label", TEXTS[`${which}_label`]);
      button.addEventListener("click", () => this._openCamera(which));
    }
    this._chip = root.querySelector(".chip");
    this._chip.querySelector("button").setAttribute("aria-label", TEXTS.photo_remove);
    this._chip.querySelector("button").addEventListener("click", () => this._dropPhoto(true));
    this._finder = root.querySelector(".finder");
    this._finderVideo = this._finder.querySelector("video");
    this._finderNote = this._finder.querySelector(".note");
    this._shutter = this._finder.querySelector(".shutter");
    this._shutter.setAttribute("aria-label", TEXTS.shutter);
    this._shutter.addEventListener("click", () => this._shoot());
    const cancel = this._finder.querySelector(".cancel");
    cancel.textContent = TEXTS.cancel;
    cancel.addEventListener("click", () => this._closeCamera());
    this._picker = this._finder.querySelector("input");
    this._picker.addEventListener("change", () => this._picked());
    const choose = this._finder.querySelector(".choose");
    choose.textContent = TEXTS.choose;
    choose.addEventListener("click", () => this._picker.click());
    // Muted because the browser would not play the sound: any tap on the talk turns it on.
    this.addEventListener("click", () => {
      if (this._video.muted) this._unmute();
    });
  }

  set hass(hass) {
    this._hass = hass;
  }

  /** Whether the text was last left on, on this device. On when nothing was kept. */
  _savedCaptions() {
    try {
      return window.localStorage.getItem(CAPTIONS_KEY) !== "off";
    } catch (err) {
      return true;
    }
  }

  /** Show or hide what was heard and answered as text; the status line always stays. */
  _setCaptions(on, keep) {
    this._captions = on;
    this._said.hidden = !on;
    this._captionsButton.setAttribute("aria-pressed", String(on));
    if (!keep) return;
    try {
      window.localStorage.setItem(CAPTIONS_KEY, on ? "on" : "off");
    } catch (err) {
      // A browser that keeps nothing: the choice holds for this talk only.
    }
  }

  disconnectedCallback() {
    this._shutDown();
  }

  /**
   * Open the avatar of this assistant and wait for its stream. Shows why not when it cannot.
   * With `listen` the microphone opens by itself once the avatar is there, where the browser
   * lets a page do that without a tap; elsewhere it waits for the tap as usual. `zoom` is how
   * far the picture is zoomed in on an upright screen, in percent.
   */
  async open({ hass, entryId, title, listen, zoom, ws }) {
    // The page's own commands for a talk: the Voice Manager page's, or My assistant's.
    this._ws = ws || TALK_WS;
    this._autoListen = !!listen;
    if (Number.isFinite(zoom)) this.style.setProperty("--zoom", String(Math.min(100, Math.max(0, zoom)) / 100));
    this._hass = hass;
    this._entryId = entryId;
    this._name.textContent = title;
    this._set("connecting");
    const pc = new RTCPeerConnection();
    this._pc = pc;
    const stream = new MediaStream();
    this._video.srcObject = stream;
    pc.addTransceiver("video", { direction: "recvonly" });
    pc.addTransceiver("audio", { direction: "recvonly" });
    pc.ontrack = (ev) => {
      stream.addTrack(ev.track);
      this._play();
    };
    pc.onconnectionstatechange = () => {
      if (this._closed) return;
      if (pc.connectionState === "connected" && this._state === "connecting") {
        this._connected();
      }
      else if (pc.connectionState === "failed" || pc.connectionState === "closed") this._fail(TEXTS.lost);
    };
    try {
      await pc.setLocalDescription(await pc.createOffer());
      await this._gathered(pc);
      const result = await hass.callWS({ type: `${this._ws}/open`, entry_id: entryId, sdp: pc.localDescription.sdp });
      if (this._closed) return;
      if (result.ok === false) {
        this._fail(Object.values(result.errors || {}).join(" "));
        return;
      }
      this._opened(result);
      await pc.setRemoteDescription({ type: "answer", sdp: result.sdp });
    } catch (err) {
      this._fail(TEXTS.failed.replace("{reason}", reason(err)));
    }
  }

  /** The server opened the avatar; `result` is what it said. */
  _opened(result) {
    this._pipeline = result.pipeline;
    // No camera buttons unless the server says a photo can be looked at for this assistant.
    this._photoReady = !!(result.photo && result.photo.ready);
    for (const button of this._shootButtons) button.hidden = !this._photoReady;
  }

  /** The avatar shows. */
  _connected() {
    this._set("idle", this._readyText());
    if (this._autoListen) this._listen(true);
  }

  _gathered(pc) {
    if (pc.iceGatheringState === "complete") return Promise.resolve();
    return new Promise((resolve) => {
      const done = () => {
        if (pc.iceGatheringState !== "complete") return;
        pc.removeEventListener("icegatheringstatechange", done);
        resolve();
      };
      pc.addEventListener("icegatheringstatechange", done);
      setTimeout(resolve, GATHER_MS);
    });
  }

  async _play() {
    try {
      await this._video.play();
    } catch (err) {
      // A browser that will not play sound unasked (no tap yet, as from a shortcut).
      console.warn("Talk: playing muted", err);
      this._playMuted();
    }
  }

  /** Muted, so the picture still moves, until the sound may play. */
  _playMuted() {
    this._video.muted = true;
    this._video.play().catch(() => {});
  }

  /**
   * Play the avatar with sound. A browser allows that in a tap, and WebKit (the iPhone app)
   * also while the page has the microphone open, which is how a talk from a shortcut gets
   * its first reply heard without a tap. Refused: muted again, until the next tap.
   */
  _unmute() {
    // One try at a time: one still waiting for the browser's answer may yet be refused,
    // and would mute again after a later one. The first starts at once, in its tap.
    const previous = this._unmuting;
    const attempt = previous ? previous.then(() => this._tryUnmute()) : this._tryUnmute();
    this._unmuting = attempt;
    attempt.finally(() => {
      if (this._unmuting === attempt) this._unmuting = null;
    });
  }

  async _tryUnmute() {
    if (!this._video.muted || this._closed) return;
    this._video.muted = false;
    try {
      await this._video.play();
    } catch (err) {
      console.warn("Talk: sound refused", err);
      this._playMuted();
    }
  }

  _set(state, text, bad) {
    this._state = state;
    this._micButton.dataset.state = state;
    const sends = state === "listening" && this._run !== null;
    this._micButton.disabled = state !== "idle" && !sends;
    this._micButton.setAttribute("aria-label", sends ? TEXTS.send : TEXTS.speak);
    // A photo is taken between turns, or in place of the turn being listened to (a talk
    // from a shortcut listens at once): never once what was said is with the assistant.
    for (const button of this._shootButtons) button.disabled = state !== "idle" && !sends;
    this._status.textContent = text === undefined ? TEXTS[state] || "" : text;
    this._status.classList.toggle("bad", !!bad);
  }

  /** Something that ends the talk: say it, and leave only Close to press. */
  _fail(text) {
    if (this._closed) return;
    this._endRun();
    this._set("failed", text, true);
  }

  _show(you, reply, picture) {
    this._said.replaceChildren();
    if (picture) {
      const shown = document.createElement("img");
      shown.alt = "";
      shown.src = picture;
      this._said.append(shown);
    }
    if (you) {
      const line = document.createElement("div");
      line.className = "you";
      line.textContent = you;
      this._said.append(line);
    }
    if (reply) {
      const line = document.createElement("div");
      line.textContent = reply;
      this._said.append(line);
    }
  }

  // A photo to ask about. It is taken between turns, sent at once, and goes with the next
  // turn: the server keeps it for that one turn only (talk.py, photo.py).

  _readyText() {
    return this._photo ? TEXTS.photo_ready : TEXTS.ready;
  }

  /** Open the viewfinder on the front camera ("me") or the back one ("this"). */
  async _openCamera(which) {
    if (this._closed || !this._photoReady) return;
    if (this._state === "listening" && this._run) {
      // The photo comes first: what the microphone heard so far is not sent.
      this._cancelRun();
    } else if (this._state !== "idle") {
      return;
    }
    this._set("camera");
    this._finderNote.textContent = "";
    this._shutter.disabled = true;
    // As in a mirror for the front camera; the photo itself is not mirrored.
    this._finderVideo.classList.toggle("mirrored", which === "me");
    this._finder.hidden = false;
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) throw new Error("no camera");
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: { facingMode: { ideal: CAMERAS[which] }, width: { ideal: 1920 }, height: { ideal: 1080 } },
      });
      if (this._closed || this._state !== "camera" || this._finder.hidden) {
        for (const track of stream.getTracks()) track.stop();
        return;
      }
      this._camera = stream;
      this._finderVideo.srcObject = stream;
      this._finderVideo.play().catch(() => {});
      this._shutter.disabled = false;
    } catch (err) {
      // Refused, or a device without one: a picture can still be chosen.
      console.warn("Talk: no camera", err);
      this._finderNote.textContent = TEXTS.no_camera;
    }
  }

  _stopCamera() {
    if (this._camera) {
      for (const track of this._camera.getTracks()) track.stop();
      this._camera = null;
    }
    this._finderVideo.srcObject = null;
  }

  /** Leave the viewfinder, with the camera off. `text` is shown when something went wrong. */
  _closeCamera(text, bad) {
    this._stopCamera();
    this._finder.hidden = true;
    this._picker.value = "";
    if (this._state === "camera") this._set("idle", text === undefined ? this._readyText() : text, bad);
  }

  _shoot() {
    const video = this._finderVideo;
    if (!this._camera || !video.videoWidth) return;
    this._usePicture(video, video.videoWidth, video.videoHeight);
  }

  async _picked() {
    const file = this._picker.files && this._picker.files[0];
    if (!file) return;
    try {
      const picture = await createImageBitmap(file);
      await this._usePicture(picture, picture.width, picture.height);
    } catch (err) {
      this._closeCamera(TEXTS.photo_failed.replace("{reason}", reason(err)), true);
    }
  }

  /** Shrink the picture, send it for the next turn, and show it above the microphone. */
  async _usePicture(source, width, height) {
    const scale = Math.min(1, PHOTO_EDGE / Math.max(width, height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(width * scale));
    canvas.height = Math.max(1, Math.round(height * scale));
    canvas.getContext("2d").drawImage(source, 0, 0, canvas.width, canvas.height);
    // The camera goes off at once: it never runs while the microphone does.
    this._stopCamera();
    this._finder.hidden = true;
    this._set("camera", TEXTS.photo_sending);
    try {
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", PHOTO_QUALITY));
      if (!blob) throw new Error("no picture");
      const data = await this._base64(blob);
      const result = await this._hass.callWS({ type: `${this._ws}/photo`, entry_id: this._entryId, data });
      if (this._closed) return;
      if (result.ok === false) throw new Error(Object.values(result.errors || {}).join(" "));
      this._dropPhoto(false);
      this._photo = { url: URL.createObjectURL(blob) };
      this._chip.querySelector("img").src = this._photo.url;
      this._chip.hidden = false;
      this._closeCamera();
    } catch (err) {
      if (!this._closed) this._closeCamera(TEXTS.photo_failed.replace("{reason}", reason(err)), true);
    }
  }

  _base64(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(",", 2)[1] || "");
      reader.onerror = () => reject(reader.error || new Error("unreadable"));
      reader.readAsDataURL(blob);
    });
  }

  /** Forget the photo that waits. With `tell` the server is told to drop it too. */
  _dropPhoto(tell) {
    const photo = this._photo;
    if (!photo) return;
    this._photo = null;
    this._chip.hidden = true;
    if (photo.url !== this._shownPhoto) URL.revokeObjectURL(photo.url);
    if (!tell) return;
    this._hass.callWS({ type: `${this._ws}/photo_clear`, entry_id: this._entryId }).catch(() => {});
    if (this._state === "idle") this._set("idle", this._readyText());
  }

  // The microphone.

  /** Open the microphone once, in the tap that asks for it. Throws when it cannot be had. */
  async _openMic() {
    if (this._mic) {
      await this._running(this._mic.context);
      return this._mic;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.AudioWorkletNode) {
      throw new Error("no microphone");
    }
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    const context = new AudioContext();
    const url = URL.createObjectURL(new Blob([RECORDER], { type: "application/javascript" }));
    try {
      await context.audioWorklet.addModule(url);
    } finally {
      URL.revokeObjectURL(url);
    }
    const node = new AudioWorkletNode(context, "vam-talk-recorder");
    const source = context.createMediaStreamSource(stream);
    source.connect(node);
    this._mic = { stream, context, source, node };
    await this._running(context);
    return this._mic;
  }

  /** Wait for the sound engine to run. Throws "tap" when the browser holds it for a tap. */
  async _running(context) {
    if (context.state === "running") return;
    const resumed = context.resume().catch(() => {});
    await Promise.race([resumed, new Promise((resolve) => setTimeout(resolve, RESUME_MS))]);
    if (context.state !== "running") throw new Error("tap");
  }

  /**
   * One turn: listen until the person stops, then wait for the avatar to have answered.
   * `unasked` is the page opening the microphone by itself: a browser that refuses that is
   * no failure, the microphone button is there to tap.
   */
  async _listen(unasked) {
    if (this._state !== "idle" || this._closed) return;
    // The tap also lets a browser play the avatar's sound, if it would not before.
    this._unmute();
    this._set("listening");
    this._show("", "");
    if (this._shownPhoto) {
      // The picture of the turn before left the caption with it.
      URL.revokeObjectURL(this._shownPhoto);
      this._shownPhoto = null;
    }
    let mic;
    try {
      mic = await this._openMic();
    } catch (err) {
      console.warn("Talk: no microphone", err);
      const waits = unasked || (err && err.message === "tap");
      this._set("idle", waits ? this._readyText() : TEXTS.no_microphone, !waits);
      return;
    }
    if (this._closed) return;
    // Opened without a tap (a shortcut): with the microphone open the sound may now play.
    this._unmute();
    const run = { unsubscribe: null, handler: null, ended: false, sending: true, waiting: [], again: false, heard: "" };
    this._run = run;
    // From here a tap sends what was said.
    this._set("listening");
    mic.node.port.onmessage = (ev) => this._audio(run, ev.data);
    try {
      run.unsubscribe = await this._hass.connection.subscribeMessage((event) => this._event(run, event), {
        type: "assist_pipeline/run",
        start_stage: "stt",
        end_stage: "tts",
        pipeline: this._pipeline,
        conversation_id: this._conversationId,
        input: { sample_rate: mic.context.sampleRate },
      });
      // Ended or cancelled while Home Assistant was still starting it: let go of it now.
      if (this._run !== run) run.unsubscribe();
    } catch (err) {
      // A turn that was given up meanwhile has nothing left to report.
      if (this._run !== run) return;
      this._endRun();
      this._set("idle", TEXTS.failed.replace("{reason}", reason(err)), true);
    }
  }

  /** The microphone was tapped: start listening, or send what was said so far. */
  _tap() {
    if (this._state === "idle") {
      this._listen(false);
      return;
    }
    const run = this._run;
    if (this._state !== "listening" || !run) return;
    // Home Assistant has not heard the end of speech yet (a noisy room): the tap ends it.
    this._stopSending(run);
    this._set("thinking");
  }

  /** A block of samples from the microphone: sent as 16-bit PCM once the run can take it. */
  _audio(run, samples) {
    if (run !== this._run || !run.sending) return;
    const pcm = new Int16Array(samples.length);
    for (let i = 0; i < samples.length; i++) {
      const sample = Math.max(-1, Math.min(1, samples[i]));
      pcm[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
    }
    if (run.handler === null) run.waiting.push(pcm);
    else this._send(run, pcm);
  }

  _send(run, pcm) {
    const bytes = new Uint8Array(1 + pcm.byteLength);
    bytes[0] = run.handler;
    bytes.set(new Uint8Array(pcm.buffer), 1);
    this._hass.connection.socket.send(bytes);
  }

  /** No more audio for this run: an empty block tells Home Assistant so. Before the run has
   * started there is nowhere to send it: run-start sends what waited, then the empty block. */
  _stopSending(run) {
    if (!run.sending) return;
    run.sending = false;
    if (run.handler !== null) this._sendEnd(run);
  }

  _sendEnd(run) {
    this._hass.connection.socket.send(new Uint8Array([run.handler]));
  }

  _event(run, event) {
    if (run !== this._run) return;
    const data = event.data || {};
    if (event.type === "run-start") {
      run.handler = data.runner_data.stt_binary_handler_id;
      for (const pcm of run.waiting) this._send(run, pcm);
      run.waiting = [];
      if (!run.sending) this._sendEnd(run);
    } else if (event.type === "stt-vad-end") {
      this._stopSending(run);
    } else if (event.type === "stt-end") {
      this._stopSending(run);
      run.heard = (data.stt_output && data.stt_output.text) || "";
      // What was heard goes to the assistant now, and the photo that waited with it: the
      // server uses it for this turn and drops it.
      if (this._photo) {
        run.picture = this._shownPhoto = this._photo.url;
        this._dropPhoto(false);
      }
      this._show(run.heard, "", run.picture);
      this._set("thinking", run.picture ? TEXTS.looking : undefined);
    } else if (event.type === "intent-end") {
      const output = data.intent_output || {};
      this._conversationId = output.conversation_id || null;
      run.again = !!output.continue_conversation;
      const speech = output.response && output.response.speech && output.response.speech.plain;
      this._show(run.heard, (speech && speech.speech) || "", run.picture);
    } else if (event.type === "error") {
      this._endRun();
      const quiet = data.code === "stt-no-text-recognized";
      this._set("idle", quiet ? TEXTS.not_heard : TEXTS.failed.replace("{reason}", data.message || data.code || "?"), !quiet);
    } else if (event.type === "run-end") {
      const again = run.again;
      this._endRun();
      this._afterReply(again);
    }
  }

  _endRun() {
    const run = this._run;
    if (!run) return;
    this._run = null;
    this._stopSending(run);
    if (this._mic) this._mic.node.port.onmessage = null;
    if (run.unsubscribe) run.unsubscribe();
  }

  /**
   * Give up the turn being listened to, so that nothing of it reaches the assistant. No end
   * of audio is sent, which would have Home Assistant work with what it heard: letting go
   * of the run makes Home Assistant cancel it (its websocket command cancels the run's task).
   */
  _cancelRun() {
    const run = this._run;
    if (!run) return;
    this._run = null;
    run.sending = false;
    run.waiting = [];
    if (this._mic) this._mic.node.port.onmessage = null;
    if (run.unsubscribe) run.unsubscribe();
  }

  /** The avatar is answering: the microphone waits until it is quiet again, then opens by
   * itself when the assistant asked something. */
  async _afterReply(again) {
    this._set("speaking");
    await this._untilQuiet();
    if (this._closed || this._state !== "speaking") return;
    this._set("idle", this._readyText());
    if (again) this._listen(true);
  }

  _untilQuiet() {
    const levels = this._openLevels();
    if (!levels) return new Promise((resolve) => setTimeout(resolve, QUIET_MS));
    return new Promise((resolve) => {
      const started = performance.now();
      let lastSound = 0;
      const check = () => {
        if (this._closed) return resolve();
        levels.analyser.getFloatTimeDomainData(levels.data);
        let peak = 0;
        for (const sample of levels.data) peak = Math.max(peak, Math.abs(sample));
        const now = performance.now();
        if (peak > QUIET_LEVEL) lastSound = now;
        const over = lastSound ? now - lastSound > QUIET_MS : now - started > FIRST_SOUND_MS;
        if (over) resolve();
        else setTimeout(check, LEVEL_POLL_MS);
      };
      check();
    });
  }

  /** A meter on the avatar's own sound, to tell when it has finished speaking. */
  _openLevels() {
    if (this._levels) return this._levels;
    const context = this._mic && this._mic.context;
    const stream = this._video.srcObject;
    if (!context || !stream || !stream.getAudioTracks().length) return null;
    try {
      const analyser = context.createAnalyser();
      analyser.fftSize = 2048;
      context.createMediaStreamSource(stream).connect(analyser);
      this._levels = { analyser, data: new Float32Array(analyser.fftSize) };
    } catch (err) {
      console.warn("Talk: cannot hear the avatar's level", err);
      return null;
    }
    return this._levels;
  }

  // Ending.

  /** End the talk and take the element off the page. */
  close() {
    this._shutDown();
    this.remove();
    this.dispatchEvent(new CustomEvent("vam-talk-closed"));
  }

  _shutDown() {
    if (this._closed) return;
    this._closed = true;
    this._endRun();
    this._stopCamera();
    this._dropPhoto(false);
    if (this._shownPhoto) URL.revokeObjectURL(this._shownPhoto);
    if (this._mic) {
      for (const track of this._mic.stream.getTracks()) track.stop();
      this._mic.context.close().catch(() => {});
      this._mic = null;
    }
    if (this._pc) {
      this._pc.onconnectionstatechange = null;
      this._pc.close();
      this._pc = null;
    }
    this._video.srcObject = null;
    if (this._hass && this._entryId) {
      this._hass.callWS({ type: `${this._ws}/close`, entry_id: this._entryId, ...this._closing }).catch(() => {});
    }
  }
}

// A video call: the assistant's ElevenLabs agent speaks through the avatar (call.py). The
// microphone stays open and goes to the agent all the time; the agent hears when somebody
// has finished, and speaking over it stops it.

const CALL_WS = "voice_assistant_manager/panel/call";
// How much of the microphone goes in one message.
const CALL_PIECE_MS = 60;

// Hands over the microphone as 16-bit samples in the rate the agent wants. Each sample is
// the mean of the ones it stands for, which also keeps out most of what the lower rate
// cannot hold.
const CALL_RECORDER = `
class VamCallRecorder extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const { rate, size } = options.processorOptions;
    this._step = sampleRate / rate;
    this._piece = new Int16Array(size);
    this._filled = 0;
    this._sum = 0;
    this._weight = 0;
  }
  _put(value) {
    const sample = Math.max(-1, Math.min(1, value));
    this._piece[this._filled++] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
    if (this._filled < this._piece.length) return;
    this.port.postMessage(this._piece.slice(0));
    this._filled = 0;
  }
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel) return true;
    for (const sample of channel) {
      let left = 1;
      while (this._weight + left >= this._step) {
        const part = this._step - this._weight;
        this._put((this._sum + sample * part) / this._step);
        left -= part;
        this._sum = 0;
        this._weight = 0;
      }
      this._sum += sample * left;
      this._weight += left;
    }
    return true;
  }
}
registerProcessor("vam-call-recorder", VamCallRecorder);
`;

const CALL_STYLE = `
.close { display: none; }
.time { font-size: 16px; font-variant-numeric: tabular-nums; text-shadow: 0 1px 4px #000; }
.mic[data-state="live"] { background: rgba(255, 255, 255, 0.9); color: #000; }
.mic[aria-pressed="true"] { background: rgba(0, 0, 0, 0.55); color: #fff; outline: 2px solid #fff; }
.mic[aria-pressed="true"]::after { content: ""; position: absolute; width: 44px; height: 4px; border-radius: 2px; background: #fff; transform: rotate(45deg); }
.mic { position: relative; }
.hang { min-width: 76px; height: 76px; padding: 0 20px; border-radius: 999px; background: #d93025; color: #fff; font-size: 16px; font-weight: 600; }
`;

const CALL_TEXTS = {
  hang_up: "Hang up",
  close: "Close",
  mute: "Mute the microphone",
  start: "Start the call",
  tap: "Tap the microphone to start the call.",
  calling: "Calling…",
  live: "",
  muted: "Your microphone is off.",
  lost: "The connection to Home Assistant was lost, so the call has ended.",
};

class VamCall extends VamTalk {
  constructor() {
    super();
    this._ws = CALL_WS;
    this._muted = false;
    this._subscription = null; // ends the call at Home Assistant
    this._handler = null; // where the microphone goes, once the agent is there
    this._recorder = null;
    this._clock = null;
    const root = this.shadowRoot;
    root.querySelector("style").append(CALL_STYLE);
    this._time = document.createElement("div");
    this._time.className = "time";
    this._captionsButton.before(this._time);
    this._hang = document.createElement("button");
    this._hang.type = "button";
    this._hang.className = "hang";
    this._hang.textContent = CALL_TEXTS.hang_up;
    this._hang.addEventListener("click", () => this.close());
    root.querySelector(".buttons").append(this._hang);
    this._onDisconnected = () => this._fail(CALL_TEXTS.lost);
  }

  open(options) {
    // Without its connection to Home Assistant a call is over there too.
    options.hass.connection.addEventListener("disconnected", this._onDisconnected);
    return super.open({ ...options, ws: CALL_WS });
  }

  _opened(result) {
    this._closing = { call: result.call };
  }

  /** The avatar shows: the microphone next, and only then the agent, which costs minutes. */
  _connected() {
    this._begin(true);
  }

  /** `unasked` is the page starting by itself, which a browser may hold for a tap. */
  async _begin(unasked) {
    this._unmute();
    this._set("starting", CALL_TEXTS.calling);
    let mic;
    try {
      mic = await this._openMic();
    } catch (err) {
      console.warn("Call: no microphone", err);
      if (this._closed) return;
      const waits = unasked || (err && err.message === "tap");
      this._set("idle", waits ? CALL_TEXTS.tap : TEXTS.no_microphone, !waits);
      return;
    }
    if (this._closed || this._state !== "starting") return;
    this._unmute();
    try {
      const subscription = await this._hass.connection.subscribeMessage(
        (event) => this._told(event, mic),
        { type: `${this._ws}/start`, entry_id: this._entryId, call: this._closing.call },
        // A call that was cut off is over, not to be started again unasked.
        { resubscribe: false }
      );
      if (this._closed || this._state === "failed") subscription().catch(() => {});
      else this._subscription = subscription;
    } catch (err) {
      this._fail(TEXTS.failed.replace("{reason}", reason(err)));
    }
  }

  _told(event, mic) {
    if (this._closed || this._state === "failed") return;
    if (event.type === "started") {
      this._handler = event.handler;
      this._startClock(event.seconds);
      this._set("live", CALL_TEXTS.live);
      this._record(mic, event.sample_rate).catch((err) => {
        console.warn("Call: the microphone cannot be recorded", err);
        this._fail(TEXTS.no_microphone);
      });
    } else if (event.type === "you") {
      this._show(event.text, "");
    } else if (event.type === "reply") {
      const you = this._said.querySelector(".you");
      this._show(you ? you.textContent : "", event.text);
    } else if (event.type === "ended") {
      if (event.text) this._fail(event.text);
      else this.close();
    }
  }

  async _record(mic, rate) {
    const url = URL.createObjectURL(new Blob([CALL_RECORDER], { type: "application/javascript" }));
    try {
      await mic.context.audioWorklet.addModule(url);
    } finally {
      URL.revokeObjectURL(url);
    }
    if (this._closed || this._handler === null) return;
    // A call has its own recorder: the one of a talk would fill up unread.
    mic.source.disconnect();
    const size = Math.round((rate * CALL_PIECE_MS) / 1000);
    this._recorder = new AudioWorkletNode(mic.context, "vam-call-recorder", { processorOptions: { rate, size } });
    this._recorder.port.onmessage = (ev) => this._sendPiece(ev.data);
    mic.source.connect(this._recorder);
  }

  _sendPiece(pcm) {
    if (this._handler === null) return;
    // Muted is silence, not nothing: the agent waits for the end of what it hears.
    if (this._muted) pcm.fill(0);
    this._send({ handler: this._handler }, pcm);
  }

  /** The microphone button: starts a call that waited for a tap, and mutes after that. */
  _tap() {
    if (this._state === "idle") {
      this._begin(false);
    } else if (this._state === "live") {
      this._muted = !this._muted;
      this._set("live", this._muted ? CALL_TEXTS.muted : CALL_TEXTS.live);
    }
  }

  _set(state, text, bad) {
    super._set(state, text, bad);
    this._micButton.disabled = state !== "idle" && state !== "live";
    this._micButton.setAttribute("aria-label", state === "live" ? CALL_TEXTS.mute : CALL_TEXTS.start);
    this._micButton.setAttribute("aria-pressed", String(state === "live" && this._muted));
  }

  /** The time left, which is what a call has a limit on. */
  _startClock(seconds) {
    const until = Date.now() + seconds * 1000;
    const show = () => {
      const left = Math.max(0, Math.round((until - Date.now()) / 1000));
      this._time.textContent = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
    };
    show();
    this._clock = setInterval(show, 1000);
  }

  /** The agent is let go and nothing is heard any more. */
  _endCall() {
    this._handler = null;
    clearInterval(this._clock);
    if (this._recorder) {
      this._recorder.port.onmessage = null;
      this._recorder.disconnect();
      this._recorder = null;
    }
    if (this._mic) for (const track of this._mic.stream.getTracks()) track.stop();
    const subscription = this._subscription;
    this._subscription = null;
    // Already over at Home Assistant when it was the one to end the call.
    if (subscription) subscription().catch(() => {});
  }

  _fail(text) {
    if (this._closed || this._state === "failed") return;
    this._endCall();
    super._fail(text);
    this._hang.textContent = CALL_TEXTS.close;
  }

  _shutDown() {
    if (this._closed) return;
    if (this._hass) this._hass.connection.removeEventListener("disconnected", this._onDisconnected);
    this._endCall();
    super._shutDown();
  }
}

if (!customElements.get("vam-talk")) customElements.define("vam-talk", VamTalk);
if (!customElements.get("vam-call")) customElements.define("vam-call", VamCall);
