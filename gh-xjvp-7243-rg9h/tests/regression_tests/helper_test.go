package scptests

import (
	"net"
	"testing"
	"time"

	"charm.land/wish/v2/scp"
	"github.com/charmbracelet/ssh"
	gossh "golang.org/x/crypto/ssh"
)

// startServer starts an in-process SSH server that serves SCP rooted at `root`.
// Returns a dial address usable by gossh clients.
func startServer(t testing.TB, root string) string {
	t.Helper()
	handler := scp.NewFileSystemHandler(root)
	srv := &ssh.Server{
		Handler: scp.Middleware(handler, handler)(func(s ssh.Session) {
			_ = s.Exit(0)
		}),
	}

	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen: %v", err)
	}

	go func() {
		if err := srv.Serve(l); err != nil && err != ssh.ErrServerClosed {
			t.Logf("serve: %v", err)
		}
	}()
	t.Cleanup(func() {
		_ = srv.Close()
		_ = l.Close()
	})
	return l.Addr().String()
}

// dial returns a new gossh session to the given address.
func dial(t testing.TB, addr string) *gossh.Session {
	t.Helper()
	cfg := &gossh.ClientConfig{
		User:            "tester",
		Auth:            []gossh.AuthMethod{},
		HostKeyCallback: gossh.InsecureIgnoreHostKey(),
		Timeout:         5 * time.Second,
	}
	conn, err := gossh.Dial("tcp", addr, cfg)
	if err != nil {
		t.Fatalf("ssh dial: %v", err)
	}
	t.Cleanup(func() { _ = conn.Close() })
	sess, err := conn.NewSession()
	if err != nil {
		t.Fatalf("new session: %v", err)
	}
	t.Cleanup(func() { _ = sess.Close() })
	return sess
}
