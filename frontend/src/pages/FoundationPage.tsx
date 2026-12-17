import BackendHealth from "../components/BackendHealth";
import styles from "./FoundationPage.module.css";

export default function FoundationPage() {
  return (
    <div className={styles.page}>
      <div className={styles.intro}>
        <p className={styles.eyebrow}>Workspace foundation</p>
        <h1 className={styles.title}>System status</h1>
        <p className={styles.description}>
          Verify the investigation API and its database connection before using the workspace.
        </p>
      </div>
      <BackendHealth />
    </div>
  );
}
