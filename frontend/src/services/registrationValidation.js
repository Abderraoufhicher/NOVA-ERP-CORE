export function validatePasswordConfirmation(password, confirmation) {
  if (!password || !confirmation) return "required";
  if (password !== confirmation) return "passwordMismatch";
  return null;
}
