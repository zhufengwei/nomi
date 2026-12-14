import { PlatformTheme } from "@/components/platform-theme";
import { LoginView } from "@/components/platform-login-view";

export const dynamic = "force-dynamic";

export default function PlatformAdminLoginPage() {
  return (
    <PlatformTheme>
      <LoginView />
    </PlatformTheme>
  );
}
