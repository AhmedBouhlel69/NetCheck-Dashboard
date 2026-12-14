# Security policy

NetCheck is a local tool that can log in to your router, so security reports are welcome.

**Report a vulnerability privately** with GitHub's "Report a vulnerability" button on the Security tab of this
repository (private vulnerability reporting). Please don't open a public issue for something exploitable. Include the
version or commit, what you did, and what happened.

Useful to know when reporting:
- The dashboard is meant to listen on `127.0.0.1` only and has no login, but answers only programs running as the
  account that runs NetCheck. Anything that lets another website (including by framing it), another account on the PC,
  another device on the network (without the phone-view PIN), or a hostile device name or Wi-Fi name run actions or code
  is in scope.
- Never include your router password, `data/router.cred`, `data/netcheck.db` or logs in a report.
