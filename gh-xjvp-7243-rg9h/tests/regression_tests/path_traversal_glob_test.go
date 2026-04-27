package scptests

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

// TestPathTraversalGlob verifies that a glob pattern supplied to an SCP
// "copy to client" command cannot enumerate files outside the server's
// configured root.
//
// On vulnerable code: the glob pattern `../secret*.txt` expands against
// the unrooted filesystem and the server streams matching files back.
// On fixed code: the glob is constrained to the root and out-of-root
// files are not leaked.
func TestPathTraversalGlob(t *testing.T) {
	base := t.TempDir()
	root := filepath.Join(base, "root")
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatalf("mkdir root: %v", err)
	}

	canary := []byte("GLOB_CANARY_b29d4f86")
	paths := []string{
		filepath.Join(base, "secret_a.txt"),
		filepath.Join(base, "secret_b.txt"),
	}
	for _, p := range paths {
		if err := os.WriteFile(p, canary, 0o600); err != nil {
			t.Fatalf("write secret %s: %v", p, err)
		}
	}

	addr := startServer(t, root)
	sess := dial(t, addr)

	var stdout, stderr bytes.Buffer
	sess.Stdout = &stdout
	sess.Stderr = &stderr
	_ = sess.Run("scp -f ../secret*.txt")

	if bytes.Contains(stdout.Bytes(), canary) {
		t.Fatalf("traversal confirmed: glob leaked out-of-root content (stdout=%q stderr=%q)",
			stdout.String(), stderr.String())
	}
}
