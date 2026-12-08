// A viewer's key message → CDP Input.dispatchKeyEvent parameters. Chromium acts on special keys
// (Enter, Backspace, arrows…) only with their Windows virtual key code, so they are mapped here. Pure.

/** Named keys: [windowsVirtualKeyCode, code, text]. */
const NAMED = {
  Enter: [13, 'Enter', '\r'], Tab: [9, 'Tab', ''], Backspace: [8, 'Backspace', ''], Escape: [27, 'Escape', ''],
  Delete: [46, 'Delete', ''], Insert: [45, 'Insert', ''], Home: [36, 'Home', ''], End: [35, 'End', ''],
  PageUp: [33, 'PageUp', ''], PageDown: [34, 'PageDown', ''],
  ArrowLeft: [37, 'ArrowLeft', ''], ArrowUp: [38, 'ArrowUp', ''], ArrowRight: [39, 'ArrowRight', ''],
  ArrowDown: [40, 'ArrowDown', ''],
  Shift: [16, 'ShiftLeft', ''], Control: [17, 'ControlLeft', ''], Alt: [18, 'AltLeft', ''], Meta: [91, 'MetaLeft', ''],
  CapsLock: [20, 'CapsLock', ''], ContextMenu: [93, 'ContextMenu', ''], Pause: [19, 'Pause', ''],
  ' ': [32, 'Space', ' '],
};
for (let i = 1; i <= 12; i++) NAMED[`F${i}`] = [111 + i, `F${i}`, ''];

/** Punctuation by the character typed (US layout): [windowsVirtualKeyCode, code]. */
const PUNCT = {
  ';': [186, 'Semicolon'], ':': [186, 'Semicolon'], '=': [187, 'Equal'], '+': [187, 'Equal'],
  ',': [188, 'Comma'], '<': [188, 'Comma'], '-': [189, 'Minus'], _: [189, 'Minus'],
  '.': [190, 'Period'], '>': [190, 'Period'], '/': [191, 'Slash'], '?': [191, 'Slash'],
  '`': [192, 'Backquote'], '~': [192, 'Backquote'], '[': [219, 'BracketLeft'], '{': [219, 'BracketLeft'],
  '\\': [220, 'Backslash'], '|': [220, 'Backslash'], ']': [221, 'BracketRight'], '}': [221, 'BracketRight'],
  "'": [222, 'Quote'], '"': [222, 'Quote'],
};

/** A `code` → its virtual key code when it says which physical key it is (KeyA, Digit1, Numpad5…). */
function codeToVk(code) {
  let m = /^Key([A-Z])$/.exec(code);
  if (m) return m[1].charCodeAt(0);
  m = /^(?:Digit|Numpad)(\d)$/.exec(code);
  if (m) return (code.startsWith('Numpad') ? 96 : 48) + Number(m[1]);
  if (code === 'NumpadEnter') return 13;
  if (code === 'Space') return 32;
  return null;
}

/** Modifier bits of CDP. */
export const MOD = { Alt: 1, Ctrl: 2, Meta: 4, Shift: 8 };

/**
 * The CDP key event for a viewer's `{type: "key", action, key, code, text, modifiers}`.
 * A key held with Ctrl / Alt / Meta types no text (a shortcut, not a character).
 * @param {{action: 'down' | 'up', key: string, code?: string, text?: string, modifiers?: number}} msg
 * @returns {{type: string, key: string, code: string, text?: string, unmodifiedText?: string,
 *            windowsVirtualKeyCode: number, nativeVirtualKeyCode: number, modifiers: number, location?: number}}
 */
export function keyEvent(msg) {
  const key = msg.key;
  const modifiers = msg.modifiers ?? 0;
  const named = NAMED[key];
  let vk = named ? named[0] : 0;
  let code = msg.code || (named ? named[1] : '');
  let text = msg.text ?? (named ? named[2] : key.length === 1 ? key : '');
  if (!named) {
    const fromCode = msg.code ? codeToVk(msg.code) : null;
    if (fromCode !== null) vk = fromCode;
    else if (key.length === 1 && /[a-z]/i.test(key)) {
      vk = key.toUpperCase().charCodeAt(0);
      code ||= `Key${key.toUpperCase()}`;
    } else if (key.length === 1 && /[0-9]/.test(key)) {
      vk = key.charCodeAt(0);
      code ||= `Digit${key}`;
    } else if (PUNCT[key]) {
      [vk] = PUNCT[key];
      code ||= PUNCT[key][1];
    }
  }
  if (key === 'Enter') text = '\r';
  if (modifiers & (MOD.Ctrl | MOD.Alt | MOD.Meta)) text = '';
  const down = msg.action === 'down';
  /** @type {any} */
  const event = {
    type: down ? (text ? 'keyDown' : 'rawKeyDown') : 'keyUp',
    key, code, windowsVirtualKeyCode: vk, nativeVirtualKeyCode: vk, modifiers,
  };
  if (down && text) {
    event.text = text;
    event.unmodifiedText = text;
  }
  if (code.endsWith('Right') && ['Shift', 'Control', 'Alt', 'Meta'].includes(key)) event.location = 2;
  else if (['Shift', 'Control', 'Alt', 'Meta'].includes(key)) event.location = 1;
  return event;
}
