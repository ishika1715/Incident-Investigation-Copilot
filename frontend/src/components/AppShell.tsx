import { NavLink, Outlet } from "react-router";

import styles from "./AppShell.module.css";

export default function AppShell() {
  return (
    <div className={styles.frame}>
      <aside className={styles.sidebar} aria-label="Application sidebar">
        <div className={styles.brandMark} aria-hidden="true">IC</div>
        <div className={styles.brandText}>
          <span className={styles.brandName}>Incident Copilot</span>
          <span className={styles.brandCaption}>Investigation workspace</span>
        </div>
        <nav className={styles.navigation} aria-label="Main navigation">
          <NavLink to="/" end className={({ isActive }) => `${styles.navLink} ${isActive ? styles.active : ""}`}>
            <span className={styles.navDot} aria-hidden="true" />
            System status
          </NavLink>
          <NavLink to="/incidents" className={({ isActive }) => `${styles.navLink} ${isActive ? styles.active : ""}`}>
            <span className={styles.navDot} aria-hidden="true" />
            Incidents
          </NavLink>
        </nav>
        <div className={styles.sidebarFooter}>Local workspace</div>
      </aside>

      <div className={styles.mainColumn}>
        <header className={styles.topbar}>
          <span className={styles.topbarLabel}>Enterprise Incident Investigation Copilot</span>
          <span className={styles.environmentLabel}>Backend-connected</span>
        </header>
        <main className={styles.content}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
