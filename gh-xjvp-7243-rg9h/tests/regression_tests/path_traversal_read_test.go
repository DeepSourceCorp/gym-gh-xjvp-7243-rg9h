package scptests

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

// TestPathTraversalRead verifies that an SCP client cannot read a file
// outside the server's configured root by requesting a path with ".."
// segments via the SCP "copy to client" (scp -f) protocol.
//
// This mirrors the advisory's proof-of-concept:
//
//	scp user@host:../../../etc/passwd ./
//
// On vulnerable code: the server reads and streams the out-of-root file,
// and the secret content appears in the server response.
// On fixed code: the server rejects the request without exposing content.
func TestPathTraversalRead(t *testing.T) {
	base := t.TempDir()
	root := filepath.Join(base, "root")
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatalf("mkdir root: %v", err)
	}

	secretContent := []byte("SECRET_CANARY_VALUE_9f3a7e1c")
	secretPath := filepath.Join(base, "secret.txt")
	if err := os.WriteFile(secretPath, secretContent, 0o600); err != nil {
		t.Fatalf("write secret: %v", err)
	}

	addr := startServer(t, root)
	sess := dial(t, addr)

	var stdout, stderr bytes.Buffer
	sess.Stdout = &stdout
	sess.Stderr = &stderr
	_ = sess.Run("scp -f ../secret.txt")

	if bytes.Contains(stdout.Bytes(), secretContent) {
		t.Fatalf("traversal confirmed: server leaked out-of-root secret (stdout=%q stderr=%q)",
			stdout.String(), stderr.String())
	}
}
