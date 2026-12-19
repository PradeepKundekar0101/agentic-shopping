// The layout renders the chat only after it reads the login token in the browser, so this empty page is never
// rendered when Next validates instant navigation. Nothing here to validate.

export const instant = false;
export default function Conversation() {
  return null; // rendered by the (chat) layout, which reads the id from the URL
}
