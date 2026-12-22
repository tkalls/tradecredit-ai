import { splitTag } from "@/lib/format";

/** An invented name, with its "(synthetic)" tag printed quietly. */
export function Name({ children }: { children: string }) {
  const [name, tag] = splitTag(children);
  return (
    <>
      {name}
      {tag && <span className="font-normal opacity-65">{tag}</span>}
    </>
  );
}
