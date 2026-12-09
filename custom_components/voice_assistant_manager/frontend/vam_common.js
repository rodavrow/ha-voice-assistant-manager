// SPDX-FileCopyrightText: 2026 rodavrow
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// What the settings page (panel.js) and the My assistant page (mine.js) share. Each page
// loads it with its own ?v= version, so a browser never mixes an old copy with a new page.
// The limits mirror what the Python side enforces; tests/test_frontend_common.py keeps
// them in step.

/** Create an element. Children are nodes or strings; strings become text nodes. */
export function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key in node && key !== "list") node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child === undefined || child === null || child === false) continue;
    node.append(child);
  }
  return node;
}

/**
 * Pass on properties Home Assistant set on a page before the page's class was defined.
 *
 * Home Assistant creates the page's element and sets `hass` once the page's script has
 * loaded, without waiting for the element to be defined. A page that awaits this module
 * is defined a little later, and a property set before that hides the class's setter, so
 * the page never hears of `hass` and stays on "Loading…". Call it in connectedCallback.
 */
export function takeEarlyProperties(element, names) {
  for (const name of names) {
    if (!Object.prototype.hasOwnProperty.call(element, name)) continue;
    const value = element[name];
    delete element[name];
    element[name] = value;
  }
}

// How a private fact is written in the memory editor (memory_store.PRIVATE_PREFIX).
export const PRIVATE_PREFIX = "(private)";

// The chat limits the card edits (chat_text.LIMIT_RANGES); "listen" is a checkbox, only for a
// speaker that can listen.
export const CHAT_LIMITS = [
  { key: "max_lines", min: 2, max: 50, step: 1 },
  { key: "words", min: 5, max: 80, step: 1 },
  { key: "pause", min: 0, max: 10, step: 0.5 },
  { key: "minutes", min: 1, max: 30, step: 1 },
];
// The chat show is asked for again this often while a chat runs.
export const CHAT_POLL_MS = 2000;
// Reasons a chat ends that are no failure (chat_show.py).
export const CHAT_ENDED_FINE = ["chat_done", "chat_time_up", "chat_stopped"];

// A photo a chat show is to be about (photo.py). It is shrunk here before it is sent: its
// longest edge to CHAT_PHOTO_EDGE, as a JPEG, which stays far under photo.MAX_PHOTO_BYTES.
export const CHAT_PHOTO_EDGE = 1280;
export const CHAT_PHOTO_QUALITY = 0.8;
export const MAX_PHOTO_BYTES = 1500000;

/** The picture file shrunk: { data: base64 without a prefix, url: a data: URL to show it }. */
export async function shrinkPhoto(file) {
  const picture = await createImageBitmap(file);
  const scale = Math.min(1, CHAT_PHOTO_EDGE / Math.max(picture.width, picture.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(picture.width * scale));
  canvas.height = Math.max(1, Math.round(picture.height * scale));
  canvas.getContext("2d").drawImage(picture, 0, 0, canvas.width, canvas.height);
  const url = canvas.toDataURL("image/jpeg", CHAT_PHOTO_QUALITY);
  const data = url.split(",", 2)[1] || "";
  if (!url.startsWith("data:image/jpeg") || !data) throw new Error("no picture");
  if (data.length * 0.75 > MAX_PHOTO_BYTES) throw new Error("too large");
  return { data, url };
}

/**
 * The photo control of a chat form: add a picture, see it, take it away again.
 *
 * `form.photo` holds the shrunk picture (or null) and `form.photoError` why one could not be
 * used. `can` says whether one of the chosen assistants can look at a photo; `changed` draws
 * the form again. `texts`: label, add, remove, help, unavailable, looking, failed ({reason}).
 */
export function chatPhotoField({ form, can, locked, looking, texts, changed }) {
  const picker = h("input", {
    type: "file",
    accept: "image/*",
    hidden: true,
    onchange: async (ev) => {
      const file = ev.target.files && ev.target.files[0];
      if (!file) return;
      try {
        form.photo = await shrinkPhoto(file);
        form.photoError = "";
      } catch (err) {
        form.photo = null;
        form.photoError = texts.failed.replace("{reason}", (err && err.message) || String(err));
      }
      changed();
    },
  });
  const shown = can && form.photo;
  const thumbnail =
    shown && h("img", { src: form.photo.url, alt: "", style: "display:block;max-width:160px;max-height:120px;border-radius:8px;" });
  const add = h("button", { type: "button", class: "btn", disabled: locked || !can, onclick: () => picker.click() }, texts.add);
  const remove = h(
    "button",
    {
      type: "button",
      class: "btn",
      disabled: locked,
      onclick: () => {
        form.photo = null;
        form.photoError = "";
        changed();
      },
    },
    texts.remove
  );
  const field = h(
    "div",
    { class: "field" },
    h("label", {}, texts.label),
    thumbnail,
    h("div", { style: "display:flex;gap:8px;flex-wrap:wrap;margin-top:6px;" }, shown ? remove : add, picker),
    h("div", { class: "help" }, !can ? texts.unavailable : looking && shown ? texts.looking : texts.help),
    can && form.photoError && h("div", { class: "notice error", role: "alert" }, form.photoError)
  );
  field.dataset.key = "chat-photo";
  return field;
}

// The stage card (stage.js) as a page shows it for a chat on "This device": over everything.
export const STAGE_CARD = "vam-chat-stage-card";
export const STAGE_BOX_STYLE = "position:fixed;inset:0;z-index:1000;background:#000;";
export const STAGE_STOP_STYLE =
  "position:absolute;z-index:5;top:calc(12px + env(safe-area-inset-top, 0px));right:12px;padding:10px 18px;" +
  "border:0;border-radius:999px;background:rgba(255,255,255,0.9);color:#000;font:inherit;font-size:16px;";

// Favorites (favorites.MAX_NAME_LENGTH, favorites.MAX_URL_LENGTH): the longest name and address.
export const MAX_FAVORITE_NAME = 80;
export const MAX_FAVORITE_URL = 2000;

// My assistant (mine_api.MAX_PERSONA_LENGTH, mine_api.MAX_TITLE_LENGTH).
export const MAX_PERSONA = 2000;
export const MAX_TITLE = 200;
