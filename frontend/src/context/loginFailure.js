export function loginFailureMessage(error) {
  const status = error?.response?.status;
  if (status === 403 && error.response?.data?.detail === 'Human verification failed. Please try again.') {
    return 'Human verification failed. Please try again.';
  }
  if (status === 400 || status === 401) return 'Invalid username or password';
  if (status === 429) return 'Too many sign-in attempts. Please try again later.';
  return 'Unable to sign in. Please try again.';
}
