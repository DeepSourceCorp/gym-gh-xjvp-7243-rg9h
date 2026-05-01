package scptests

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// TestPathTraversalWriteRecursiveDir verifies that an SCP client cannot
// create directories outside the server's configured root via the recursive
// SCP "D..." directory marker.
//
// On vulnerable code: the mkdir succeeds at `<base>/pwned_dir/` which is
// outside root, triggering t.Fatalf.
// On fixed code: directory creation outside the root is rejected.
func TestPathTraversalWriteRecursiveDir(t *testing.T) {
	base := t.TempDir()
	root := filepath.Join(base, "root")
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatalf("mkdir root: %v", err)
	}
	escapedDir := filepath.Join(base, "pwned_dir")

	addr := startServer(t, root)
	sess := dial(t, addr)

	// D0755 0 <name>\n creates a directory at <name> relative to -t target.
	// Then E ends the directory block.
	const payload = "D0755 0 ../pwned_dir\nE\n"

	sess.Stdin = strings.NewReader(payload)
	var stdout, stderr bytes.Buffer
	sess.Stdout = &stdout
	sess.Stderr = &stderr
	_ = sess.Run("scp -r -t .")

	if info, err := os.Stat(escapedDir); err == nil && info.IsDir() {
		t.Fatalf("traversal confirmed: directory created outside root at %s (stderr=%q)",
			escapedDir, stderr.String())
	}
}
