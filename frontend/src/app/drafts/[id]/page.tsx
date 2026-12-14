import DiscoveryDraftView from "@/views/DiscoveryDraftView";

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <DiscoveryDraftView draftId={Number(id)} />;
}
