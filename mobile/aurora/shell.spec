Name: @id@
Summary: @name@
Version: @version@
Release: @build@
License: Proprietary
URL: @origin@
Source0: %{name}-%{version}.tar.bz2
Requires: sailfishsilica-qt5
BuildRequires: pkgconfig(auroraapp) pkgconfig(aurorawebview)
BuildRequires: pkgconfig(Qt5Quick) pkgconfig(Qt5Qml) pkgconfig(Qt5DBus)

%description
@name@ for Aurora OS

%prep
%autosetup

%build
%qmake5
%make_build

%install
%make_install

%files
%defattr(-,root,root,-)
%{_bindir}/%{name}
%defattr(644,root,root,755)
%{_datadir}/%{name}
%{_datadir}/applications/%{name}.desktop
%{_datadir}/icons/hicolor/*/apps/%{name}.png
