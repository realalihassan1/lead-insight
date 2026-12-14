import DiscoveryReviewQueueView from "@/views/DiscoveryReviewQueueView";

export default async function Page({ params }: { params: Promise<{ sessionId: string }> }) {
  const { sessionId } = await params;
  return <DiscoveryReviewQueueView sessionId={sessionId} />;
}
