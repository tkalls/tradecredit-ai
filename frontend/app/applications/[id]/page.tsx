import { Application } from "@/components/Application";

export const metadata = { title: "Application" };

export default async function ApplicationPage({ params }: PageProps<"/applications/[id]">) {
  const { id } = await params;
  return <Application id={id} />;
}
