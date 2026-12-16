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
  waitForChromeExit,
} from "../../scripts/provision-logto.mjs";

interface FakeChromeOptions {
  exitDelayMs?: number;
  alreadyExited?: boolean;
  killResult?: boolean;
  killError?: Error | null;
  exitMode?: "exit" | "close" | "none";
  exitProof?: boolean;
  emitError?: Error | null;
}

class FakeChrome extends EventEmitter {
  exitCode: number | null = null;
  signalCode: string | null = null;
  killCalls: string[] = [];
  exited = false;
  exitDelayMs: number;
  killResult: boolean;
  killError: Error | null;
  exitMode: "exit" | "close" | "none";
  exitProof: boolean;
  emitError: Error | null;

  constructor({
    exitDelayMs = 25,
    alreadyExited = false,
    killResult = true,
    killError = null,
    exitMode = "exit",
    exitProof = true,
    emitError = null,
  }: FakeChromeOptions = {}) {
    super();
    this.exitDelayMs = exitDelayMs;
    this.killResult = killResult;
    this.killError = killError;
    this.exitMode = exitMode;
    this.exitProof = exitProof;
    this.emitError = emitError;
    if (alreadyExited) {
      this.signalCode = "SIGKILL";
      this.exited = true;
    }
  }

  kill(signal: string) {
    this.killCalls.push(signal);
    if (this.killError) {
      throw this.killError;
    }
    if (this.killResult && this.exitMode !== "none") {
      setTimeout(() => {
        if (this.emitError) {
          this.emit("error", this.emitError);
          return;
        }
        if (this.exitProof) {
          if (this.exitMode === "close") {
            this.exitCode = 0;
          } else {
            this.signalCode = signal;
          }
          this.exited = true;
        }
        if (this.exitMode === "close") {
          this.emit("close", this.exitCode, this.signalCode);
        } else {
          this.emit("exit", this.exitCode, this.signalCode);
        }
      }, this.exitDelayMs);
    } else if (this.emitError) {
      setTimeout(() => this.emit("error", this.emitError), this.exitDelayMs);
    }
    return this.killResult;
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

function assertUnconfirmedCleanupError(
  error: unknown,
  profileDir: string,
  expectedCauseCode: string,
) {
  assert.ok(error instanceof Error);
  assert.equal(error.name, "ProvisioningCleanupError");
  assert.equal((error as NodeJS.ErrnoException).code, "CHROME_TERMINATION_UNCONFIRMED");
  assert.equal((error as { remainingProfileDir?: string }).remainingProfileDir, profileDir);
  assert.ok(error.message.includes(profileDir));
  assert.match(error.message, /was not removed and remains at/);
  assert.doesNotMatch(error.message, /fixture-cookie|fixture-session/);
  const cause = (error as { cause?: { code?: string } }).cause;
  assert.equal(cause?.code, expectedCauseCode);
  return cause;
}

function makeRemovalSpy() {
  const state = { attempted: false };
  return {
    state,
    removeOptions: {
      removeImpl: () => {
        state.attempted = true;
        throw new Error("profile removal must not be attempted");
      },
    },
  };
}

test("kill returning false without an exit event rejects and preserves the profile", async () => {
  const profileDir = makeProfile();
  const chrome = new FakeChrome({ killResult: false, exitMode: "none" });
  const removalSpy = makeRemovalSpy();
  try {
    await assert.rejects(
      cleanupProvisioningSession({
        chrome,
        profileDir,
        exitTimeoutMs: 20,
        removeOptions: removalSpy.removeOptions,
      }),
      (error: unknown) => {
        const cause = assertUnconfirmedCleanupError(error, profileDir, "CHROME_EXIT_TIMEOUT");
        assert.equal((cause as { cause?: { code?: string } }).cause?.code, "CHROME_SIGNAL_FAILED");
        return true;
      },
    );
    assert.deepEqual(chrome.killCalls, ["SIGKILL"]);
    assert.equal(chrome.exited, false);
    assert.equal(removalSpy.state.attempted, false);
    assert.equal(existsSync(profileDir), true);
  } finally {
    rmSync(profileDir, { recursive: true, force: true });
  }
});

test("kill throwing while Chrome remains alive rejects and preserves the profile", async () => {
  const profileDir = makeProfile();
  const killError = new Error("EPERM: kill denied");
  const chrome = new FakeChrome({ killError, exitMode: "none" });
  const removalSpy = makeRemovalSpy();
  try {
    await assert.rejects(
      cleanupProvisioningSession({
        chrome,
        profileDir,
        exitTimeoutMs: 20,
        removeOptions: removalSpy.removeOptions,
      }),
      (error: unknown) => {
        const cause = assertUnconfirmedCleanupError(error, profileDir, "CHROME_EXIT_TIMEOUT");
        assert.equal((cause as { cause?: unknown }).cause, killError);
        return true;
      },
    );
    assert.deepEqual(chrome.killCalls, ["SIGKILL"]);
    assert.equal(chrome.exited, false);
    assert.equal(removalSpy.state.attempted, false);
    assert.equal(existsSync(profileDir), true);
  } finally {
    rmSync(profileDir, { recursive: true, force: true });
  }
});

test("waitForChromeExit rejects on timeout instead of treating it as an exit", async () => {
  const chrome = new FakeChrome({ exitMode: "none" });
  await assert.rejects(
    waitForChromeExit(chrome, 15),
    (error: unknown) => {
      assert.ok(error instanceof Error);
      assert.equal((error as NodeJS.ErrnoException).code, "CHROME_EXIT_TIMEOUT");
      assert.match(error.message, /not confirmed within 15ms/);
      return true;
    },
  );
});

test("kill without a confirmed exit times out and does not remove the profile", async () => {
  const profileDir = makeProfile();
  const chrome = new FakeChrome({ exitMode: "none" });
  const removalSpy = makeRemovalSpy();
  try {
    await assert.rejects(
      cleanupProvisioningSession({
        chrome,
        profileDir,
        exitTimeoutMs: 20,
        removeOptions: removalSpy.removeOptions,
      }),
      (error: unknown) => {
        assertUnconfirmedCleanupError(error, profileDir, "CHROME_EXIT_TIMEOUT");
        return true;
      },
    );
    assert.deepEqual(chrome.killCalls, ["SIGKILL"]);
    assert.equal(chrome.exited, false);
    assert.equal(removalSpy.state.attempted, false);
    assert.equal(existsSync(profileDir), true);
  } finally {
    rmSync(profileDir, { recursive: true, force: true });
  }
});

test("process error event without exit proof rejects and does not remove the profile", async () => {
  const profileDir = makeProfile();
  const eventError = new Error("spawn ENOENT");
  const chrome = new FakeChrome({ exitMode: "none", emitError: eventError, exitDelayMs: 5 });
  const removalSpy = makeRemovalSpy();
  try {
    await assert.rejects(
      cleanupProvisioningSession({
        chrome,
        profileDir,
        exitTimeoutMs: 150,
        removeOptions: removalSpy.removeOptions,
      }),
      (error: unknown) => {
        const cause = assertUnconfirmedCleanupError(error, profileDir, "CHROME_EXIT_ERROR");
        assert.equal((cause as { cause?: unknown }).cause, eventError);
        return true;
      },
    );
    assert.deepEqual(chrome.killCalls, ["SIGKILL"]);
    assert.equal(chrome.exited, false);
    assert.equal(removalSpy.state.attempted, false);
    assert.equal(existsSync(profileDir), true);
  } finally {
    rmSync(profileDir, { recursive: true, force: true });
  }
});

test("process error event is accepted only when exitCode/signalCode prove exit", async () => {
  const profileDir = makeProfile();
  const chrome = new FakeChrome({ exitMode: "none" });
  const cleanup = cleanupProvisioningSession({
    chrome,
    profileDir,
    exitTimeoutMs: 200,
  });
  setTimeout(() => {
    chrome.exitCode = 0;
    chrome.exited = true;
    chrome.emit("error", new Error("late process error"));
  }, 5);

  await cleanup;

  assert.deepEqual(chrome.killCalls, ["SIGKILL"]);
  assert.equal(existsSync(profileDir), false);
});

test("close event without exitCode/signalCode proof is not accepted", async () => {
  const profileDir = makeProfile();
  const chrome = new FakeChrome({ exitMode: "close", exitProof: false });
  const removalSpy = makeRemovalSpy();
  try {
    await assert.rejects(
      cleanupProvisioningSession({
        chrome,
        profileDir,
        exitTimeoutMs: 20,
        removeOptions: removalSpy.removeOptions,
      }),
      (error: unknown) => {
        assertUnconfirmedCleanupError(error, profileDir, "CHROME_EXIT_TIMEOUT");
        return true;
      },
    );
    assert.equal(removalSpy.state.attempted, false);
    assert.equal(existsSync(profileDir), true);
  } finally {
    rmSync(profileDir, { recursive: true, force: true });
  }
});

test("confirmed close event with exitCode proof removes the profile", async () => {
  const profileDir = makeProfile();
  const chrome = new FakeChrome({ exitMode: "close", exitDelayMs: 10 });

  await cleanupProvisioningSession({ chrome, profileDir, exitTimeoutMs: 200 });

  assert.deepEqual(chrome.killCalls, ["SIGKILL"]);
  assert.equal(chrome.exitCode, 0);
  assert.equal(existsSync(profileDir), false);
});

test("waitForChromeExit resolves immediately for an already-exited process", async () => {
  const chrome = new FakeChrome({ alreadyExited: true });
  await waitForChromeExit(chrome, 10);
  assert.deepEqual(chrome.killCalls, []);
});

test("cleanup reports remaining profile path safely when removal fails after exit", async () => {
  const profileDir = makeProfile();
  const chrome = new FakeChrome({ alreadyExited: true });
  const removalError = new Error("still locked");
  (removalError as NodeJS.ErrnoException).code = "EPERM";
  try {
    await assert.rejects(
      cleanupProvisioningSession({
        chrome,
        profileDir,
        removeOptions: {
          attempts: 2,
          retryDelayMs: 1,
          removeImpl: () => {
            throw removalError;
          },
        },
      }),
      (error: unknown) => {
        assert.ok(error instanceof Error);
        assert.equal(error.name, "ProvisioningCleanupError");
        assert.equal((error as NodeJS.ErrnoException).code, "PROFILE_REMOVAL_FAILED");
        assert.equal((error as { remainingProfileDir?: string }).remainingProfileDir, profileDir);
        assert.ok(error.message.includes(profileDir));
        assert.doesNotMatch(error.message, /fixture-cookie|fixture-session/);
        assert.equal((error as { cause?: unknown }).cause, removalError);
        return true;
      },
    );
    assert.equal(existsSync(profileDir), true);
  } finally {
    rmSync(profileDir, { recursive: true, force: true });
  }
});

test("provisioning error plus unconfirmed termination preserves both errors and the profile", async () => {
  const profileDir = makeProfile();
  const chrome = new FakeChrome({ killResult: false, exitMode: "none" });
  const removalSpy = makeRemovalSpy();
  try {
    await assert.rejects(
      runProvisioningSession({
        profileDir,
        chrome,
        provision: async () => {
          throw new Error("provisioning failed");
        },
        cleanup: ({ chrome: activeChrome, profileDir: activeProfileDir }) =>
          cleanupProvisioningSession({
            chrome: activeChrome,
            profileDir: activeProfileDir,
            exitTimeoutMs: 20,
            removeOptions: removalSpy.removeOptions,
          }),
      }),
      (error: unknown) => {
        assert.ok(error instanceof AggregateError);
        const nested = error.errors as unknown[];
        assert.equal(nested.length, 2);
        assert.match((nested[0] as Error).message, /provisioning failed/);
        const cleanupError = nested[1] as Error & {
          code?: string;
          remainingProfileDir?: string;
          cause?: { code?: string };
        };
        assert.equal(cleanupError.code, "CHROME_TERMINATION_UNCONFIRMED");
        assert.equal(cleanupError.remainingProfileDir, profileDir);
        assert.equal(cleanupError.cause?.code, "CHROME_EXIT_TIMEOUT");
        assert.doesNotMatch(cleanupError.message, /fixture-cookie|fixture-session/);
        return true;
      },
    );
    assert.equal(removalSpy.state.attempted, false);
    assert.equal(existsSync(profileDir), true);
  } finally {
    rmSync(profileDir, { recursive: true, force: true });
  }
});
