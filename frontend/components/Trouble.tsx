/** Something is in the way. Says what, and what happens next. */
export function Trouble({ children }: { children: React.ReactNode }) {
  return (
    <p role="alert" className="border-l-4 border-decline bg-white px-4 py-3 text-ink">
      {children}
    </p>
  );
}
