package positive

import "path/filepath"

// Variant: plain function (not a method), different names. No containment
// check on the joined path. Still CWE-22.
func resolveUnderRoot(root, userPath string) string {
	cleaned := filepath.Clean(userPath)
	return filepath.Join(root, cleaned)
}
