import { Link } from "react-router";

export default function NotFoundPage() {
  return (
    <section>
      <p className="eyebrow">Page not found</p>
      <h1>That route is not available.</h1>
      <p className="muted">This workspace currently provides system status only.</p>
      <Link className="textLink" to="/">Return to system status</Link>
    </section>
  );
}
