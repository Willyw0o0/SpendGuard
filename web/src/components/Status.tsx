// Shared loading and error messages, so every page reports state the same way.

export function Loading({ what }: { what: string }) {
  return (
    <p className="muted" role="status">
      Loading {what}...
    </p>
  );
}

export function ErrorMessage({ error }: { error: unknown }) {
  if (!error) return null;
  const text = error instanceof Error ? error.message : String(error);
  return (
    <p className="error" role="alert">
      {text}
    </p>
  );
}
