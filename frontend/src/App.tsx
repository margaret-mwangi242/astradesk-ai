import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import { AuthPage } from "./pages/AuthPage";
import { WorkspacesPage } from "./pages/WorkspacesPage";
import { WorkspaceLayout } from "./components/WorkspaceLayout";
import { OverviewPage } from "./pages/OverviewPage";
import { InboxPage } from "./pages/InboxPage";
import { ProductsPage } from "./pages/ProductsPage";
import { AssistantPage } from "./pages/AssistantPage";
import { ChannelsPage } from "./pages/ChannelsPage";
import { TeamPage } from "./pages/TeamPage";
import { InvitePage } from "./pages/InvitePage";
import { SettingsPage } from "./pages/SettingsPage";

export default function App() {
  const { user, loading } = useAuth();
  if (loading) return <div className="center muted">Loading…</div>;
  if (!user) {
    return (
      <Routes>
        <Route path="/register" element={<AuthPage mode="register" />} />
        <Route path="/invite/:token" element={<InvitePage />} />
        <Route path="*" element={<AuthPage mode="login" />} />
      </Routes>
    );
  }
  return (
    <Routes>
      <Route path="/" element={<WorkspacesPage />} />
      <Route path="/invite/:token" element={<InvitePage />} />
      <Route path="/w/:workspaceId" element={<WorkspaceLayout />}>
        <Route index element={<OverviewPage />} />
        <Route path="inbox" element={<InboxPage />} />
        <Route path="inbox/:conversationId" element={<InboxPage />} />
        <Route path="products" element={<ProductsPage />} />
        <Route path="assistant" element={<AssistantPage />} />
        <Route path="channels" element={<ChannelsPage />} />
        <Route path="team" element={<TeamPage />} />
        <Route path="settings" element={<SettingsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
