# Runs a local mirror of ghcr.io/gemini-rtsw/rpm-repo:latest as a systemd
# service, and a timer that pulls new :latest images and restarts it.
# Built by gemini-rtsw-ci (profile: lightweight).

# $GIT_HASH is passed in by build_rpm.sh; git is only the fallback.
%define git_hash %(if [ -n "$GIT_HASH" ]; then echo "$GIT_HASH"; else git rev-parse --short HEAD 2>/dev/null || echo nogit; fi)

# Build time (UTC) between the release number and the hash, so a later build
# always sorts higher for rpm and dnf. With only the hash there, builds of one
# release were ordered by their hash letters and `dnf upgrade` could pick an
# older build. $BUILD_STAMP overrides it (for a reproducible rebuild).
%define build_stamp %(if [ -n "$BUILD_STAMP" ]; then echo "$BUILD_STAMP"; else date -u +%%Y%%m%%d%%H%%M; fi)

Name:      rpm-repo-mirror
Version:   1.0.2
Release:   1.%{build_stamp}.git%{git_hash}%{?dist}
Summary:   Local mirror of the gemini-rtsw RPM repository, kept current by systemd
License:   Proprietary
Source0:   %{name}-%{version}.tar.gz
BuildArch: noarch
BuildRequires: systemd-rpm-macros
Requires:  systemd
Requires:  util-linux
# pull checks that ghcr.io answers before each try (curl --connect-timeout)
Requires:  curl

%description
Serves ghcr.io/gemini-rtsw/rpm-repo:latest over HTTP (default port 8081,
path /rpm-repo/) and checks every minute for a new image. Pulls run as
the user in /etc/sysconfig/rpm-repo-mirror (default software), which needs
a docker login to ghcr.io with read:packages.

%prep
%autosetup

%build

%install
install -Dpm 0644 deploy/%{name}.service        %{buildroot}%{_unitdir}/%{name}.service
install -Dpm 0644 deploy/%{name}-update.service %{buildroot}%{_unitdir}/%{name}-update.service
install -Dpm 0644 deploy/%{name}-update.timer   %{buildroot}%{_unitdir}/%{name}-update.timer
install -Dpm 0755 deploy/pull.sh                %{buildroot}%{_libexecdir}/%{name}/pull
install -Dpm 0644 deploy/%{name}.sysconfig      %{buildroot}%{_sysconfdir}/sysconfig/%{name}
install -Dpm 0755 deploy/nginx-extras.sh        %{buildroot}%{_libexecdir}/%{name}/nginx-extras
install -dm 0755                                %{buildroot}%{_sysconfdir}/%{name}/nginx.d
install -Dpm 0644 deploy/nginx.d/bootsmith-report.conf.example \
                  %{buildroot}%{_datadir}/%{name}/nginx.d/bootsmith-report.conf.example

%post
%systemd_post %{name}.service %{name}-update.timer
%preun
%systemd_preun %{name}.service %{name}-update.timer
%postun
%systemd_postun_with_restart %{name}.service

%files
%{_unitdir}/%{name}.service
%{_unitdir}/%{name}-update.service
%{_unitdir}/%{name}-update.timer
%{_libexecdir}/%{name}/pull
%{_libexecdir}/%{name}/nginx-extras
%config(noreplace) %{_sysconfdir}/sysconfig/%{name}
%dir %{_sysconfdir}/%{name}
%dir %{_sysconfdir}/%{name}/nginx.d
%{_datadir}/%{name}

%changelog
* Thu Dec 03 2026 Patrick Parks <patrick.parks@noirlab.edu> - 1.0.2-1
- Optional extra nginx rules from /etc/rpm-repo-mirror/nginx.d, checked with
  nginx -t before each start; rejected rules are left out, never fatal.
- Example rule passing Bootsmith install reports through the repo port.
- Pulls wait for a ghcr.io address that answers (2 s check) and retry up to
  3 times: from the summit only some of ghcr.io's rotating addresses connect
  at a time, and a pull on a blocked one used to fail the whole run.

* Wed Nov 18 2026 Hawi Stecher <hawi.stecher@noirlab.edu> - 1.0.1-1
- Update timer polls every minute (was 15 min + up to 60 s random delay).

* Tue Nov 17 2026 Hawi Stecher <hawi.stecher@noirlab.edu> - 1.0.0-1
- Initial package: mirror service and 15-minute update timer.
