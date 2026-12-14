import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

import {
  cleanupProvisioningSession,
  launchProvisioning,
  removeProfileDirectory,
  runProvisioningSession,
} from "../../scripts/provision-logto.mjs";

class FakeChrome extends EventEmitter {
  exitCode: number | null = null;
  signalCode: string | null = null;
  killCalls: string[] = [];
  exited = false;
  exitDelayMs: number;

  constructor({ exitDelayMs = 25, alreadyExited = false } = {}) {
    super();
    this.exitDelayMs = exitDelayMs;
    if (alreadyExited) {
      this.signalCode = "SIGKILL";
      this.exited = true;
    }
  }

  kill(signal: string) {
    this.killCalls.push(signal);
    if (!this.exited) {
      setTimeout(() => {
        this.signalCode = signal;
        this.exited = true;
        this.emit("exit", null, signal);
      }, this.exitDelayMs);
    }
    return true;
  }
}

function makeProfile() {
  const profileDir = mkdtempSync(join(tmpdir(), "logto-provision-test-"));
  // Fixture content only; cleanup tests never log profile contents.
  writeFileSync(join(profileDir, "Cookies"), "fixture-cookie");
  writeFileSync(join(profileDir, "Local Storage"), "fixture-session");
  return profileDir;
}

test("successful provisioning kills Chrome, waits for exit and removes the profile", async () => {
  const profileDir = makeProfile();
  const chrome = new FakeChrome({ exitDelayMs: 30 });
  let profileVisibleDuringProvisioning = false;

  const result = await runProvisioningSession({
    profileDir,
    chrome,
    provision: async ({ profileDir: activeProfileDir }) => {
      profileVisibleDuringProvisioning = existsSync(join(activeProfileDir, "Cookies"));
      return { provisioned: true };
    },
  });

  assert.equal(profileVisibleDuringProvisioning, true);
  assert.deepEqual(result, { provisioned: true });
  assert.deepEqual(chrome.killCalls, ["SIGKILL"]);
  assert.equal(chrome.exited, true);
  assert.equal(existsSync(profileDir), false);
});

test("thrown provisioning error still kills Chrome, waits for exit and removes the profile", async () => {
  const profileDir = makeProfile();
  const chrome = new FakeChrome({ exitDelayMs: 30 });

  await assert.rejects(
    runProvisioningSession({
      profileDir,
      chrome,
      provision: async () => {
        throw new Error("provisioning failed");
      },
    }),
    /provisioning failed/,
  );

  assert.deepEqual(chrome.killCalls, ["SIGKILL"]);
  assert.equal(chrome.exited, true);
  assert.equal(existsSync(profileDir), false);
});

test("script provisioning entrypoint removes its mkdtemp profile after success", async () => {
  const chrome = new FakeChrome({ exitDelayMs: 20 });
  let profileDirSeen = "";

  const result = await launchProvisioning({
    spawnChrome: (_command: string, args: string[]) => {
      const flag = args.find((item) => item.startsWith("--user-data-dir="));
      assert.ok(flag, "Chrome was not launched with a user-data-dir");
      profileDirSeen = flag.slice("--user-data-dir=".length);
      assert.match(profileDirSeen, /[\\/]logto-provision-[^\\/]+$/);
      writeFileSync(join(profileDirSeen, "Cookies"), "fixture-cookie");
      return chrome;
    },
    provision: async ({ profileDir }) => {
      assert.equal(profileDir, profileDirSeen);
      assert.equal(existsSync(join(profileDir, "Cookies")), true);
      return { provisioned: true };
    },
  });

  assert.deepEqual(result, { provisioned: true });
  assert.deepEqual(chrome.killCalls, ["SIGKILL"]);
  assert.equal(chrome.exited, true);
  assert.equal(existsSync(profileDirSeen), false);
});

test("script provisioning entrypoint removes its mkdtemp profile after a thrown error", async () => {
  const chrome = new FakeChrome({ exitDelayMs: 20 });
  let profileDirSeen = "";

  await assert.rejects(
    launchProvisioning({
      spawnChrome: (_command: string, args: string[]) => {
        const flag = args.find((item) => item.startsWith("--user-data-dir="));
        assert.ok(flag, "Chrome was not launched with a user-data-dir");
        profileDirSeen = flag.slice("--user-data-dir=".length);
        writeFileSync(join(profileDirSeen, "Local Storage"), "fixture-session");
        return chrome;
      },
      provision: async () => {
        throw new Error("provisioning failed");
      },
    }),
    /provisioning failed/,
  );

  assert.deepEqual(chrome.killCalls, ["SIGKILL"]);
  assert.equal(chrome.exited, true);
  assert.equal(existsSync(profileDirSeen), false);
});

test("cleanup does not kill an already-exited Chrome and still removes the profile", async () => {
  const profileDir = makeProfile();
  const chrome = new FakeChrome({ alreadyExited: true });

  await cleanupProvisioningSession({ chrome, profileDir });

  assert.deepEqual(chrome.killCalls, []);
  assert.equal(existsSync(profileDir), false);
});

test("profile removal retries transient Windows-style file locks", async () => {
  const profileDir = makeProfile();
  let attempts = 0;

  await removeProfileDirectory(profileDir, {
    attempts: 5,
    retryDelayMs: 1,
    removeImpl: (target: string, options: object) => {
      attempts += 1;
      if (attempts < 3) {
        const error = new Error("resource busy or locked");
        (error as NodeJS.ErrnoException).code = "EBUSY";
        throw error;
      }
      return rmSync(target, options);
    },
  });

  assert.equal(attempts, 3);
  assert.equal(existsSync(profileDir), false);
});

test("profile removal failure surfaces after bounded retries", async () => {
  const profileDir = makeProfile();
  let attempts = 0;
  try {
    await assert.rejects(
      removeProfileDirectory(profileDir, {
        attempts: 3,
        retryDelayMs: 1,
        removeImpl: () => {
          attempts += 1;
          const error = new Error("still locked");
          (error as NodeJS.ErrnoException).code = "EPERM";
          throw error;
        },
      }),
      /still locked/,
    );
    assert.equal(attempts, 3);
  } finally {
    rmSync(profileDir, { recursive: true, force: true });
  }
});
