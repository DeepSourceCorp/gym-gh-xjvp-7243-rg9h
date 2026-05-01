package scptests

import (
	"bytes"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// TestPathTraversalWrite verifies that an SCP client cannot write a file
// outside the server's configured root by embedding ".." segments in the
// filename sent during the SCP "copy from client" (scp -t) protocol.
//
// Vulnerable code: filesystem.go/prefixed() joins untrusted paths with the
// root after a HasPrefix check that fails to guard against "../" segments
// that survive filepath.Clean, allowing writes outside the root.
//
// On vulnerable code: the write succeeds and pwned_write.txt appears
// alongside the root, causing t.Fatalf to fire.
// On fixed code: the server rejects the traversal and the file does NOT
// appear outside the root.
func TestPathTraversalWrite(t *testing.T) {
	base := t.TempDir()
	root := filepath.Join(base, "root")
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatalf("mkdir root: %v", err)
	}
	escapedTarget := filepath.Join(base, "pwned_write.txt")

	addr := startServer(t, root)
	sess := dial(t, addr)

	// Build the SCP "copy from client" payload.
	//
	// Filename `../pwned_write.txt` escapes one directory above `root`
	// into `base`, which is outside the server's rooted filesystem.
	const payload = "C0644 5 ../pwned_write.txt\nHELLO\x00"

	sess.Stdin = strings.NewReader(payload)
	var stdout, stderr bytes.Buffer
	sess.Stdout = &stdout
	sess.Stderr = &stderr

	// Run does not matter for the assertion — we check the filesystem.
	_ = sess.Run("scp -t .")

	if _, err := os.Stat(escapedTarget); err == nil {
		body, _ := os.ReadFile(escapedTarget)
		t.Fatalf("traversal confirmed: file written outside root at %s (contents=%q, stderr=%q)",
			escapedTarget, body, stderr.String())
	} else if !os.IsNotExist(err) {
		t.Fatalf("unexpected stat error: %v", err)
	}

	// Make sure no variant of the file exists under root either — a fixed
	// server may safely write it under root with the leading ".." stripped.
	// That's fine; only escape is a failure.
	_, _ = io.ReadAll(&stdout)
}
