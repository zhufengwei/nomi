import { PlatformAdminShell } from "@/components/platform-admin-shell";
import { PlatformProviders } from "@/components/platform-providers";

export const dynamic = "force-dynamic";

export default function PlatformAdminConsoleLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <PlatformProviders>
      <PlatformAdminShell>{children}</PlatformAdminShell>
    </PlatformProviders>
  );
}
