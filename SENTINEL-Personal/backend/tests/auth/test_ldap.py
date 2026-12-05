from sentinel.auth.ldap import LdapDirectory
from sentinel.config import Settings


class FakeConn:
    def __init__(self):
        self.search_filters = []

    def search(self, search_base, search_filter, attributes=None):
        self.search_filters.append(search_filter)
        self.entries = []

    def unbind(self):
        pass


def test_ldap_bind_uses_upn_suffix_and_escapes_filter():
    seen_binds = []
    fake_conn = FakeConn()

    def conn_factory(server, user, password, auto_bind=True):
        seen_binds.append(user)
        return fake_conn

    s = Settings(ldap_upn_suffix="corp.example.com", ldap_base_dn="dc=corp,dc=example,dc=com")
    d = LdapDirectory(s, conn_factory=conn_factory)
    d.authenticate("alice(1)", "pw")

    assert seen_binds[0] == "alice(1)@corp.example.com"
    assert "\\28" in fake_conn.search_filters[0]
    assert "\\29" in fake_conn.search_filters[0]
