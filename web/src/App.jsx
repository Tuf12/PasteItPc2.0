// One React app, two shells. SessionProvider sits above the switch so
// a resize between phone and desktop keeps the same project and player.
import { useEffect, useState } from "react";
import DesktopShell from "./DesktopShell.jsx";
import MobileShell from "./MobileShell.jsx";
import { SessionProvider } from "./session.jsx";

// Matches the CSS breakpoint in index.css. Below this, the phone shell wins.
const PHONE_QUERY = "(max-width: 767px)";

function usePhoneShell() {
  const [phone, setPhone] = useState(() => window.matchMedia(PHONE_QUERY).matches);

  useEffect(() => {
    const media = window.matchMedia(PHONE_QUERY);
    const onChange = () => setPhone(media.matches);
    onChange();
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, []);

  return phone;
}

export default function App() {
  const phone = usePhoneShell();
  const Shell = phone ? MobileShell : DesktopShell;
  return (
    <SessionProvider>
      <Shell />
    </SessionProvider>
  );
}
