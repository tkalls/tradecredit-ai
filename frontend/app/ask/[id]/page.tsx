import { Ask } from "@/components/Ask";

export const metadata = { title: "Would you lend?" };

export default async function AskPage({ params }: PageProps<"/ask/[id]">) {
  const { id } = await params;
  return <Ask id={id} />;
}
