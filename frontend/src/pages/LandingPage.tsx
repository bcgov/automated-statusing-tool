import "./LandingPage.scss";
import { useCallback, useState } from "react";
import type { User } from "oidc-client-ts";
import ASTForm, { INITIAL_INPUTS, type FormInputs } from "../components/ast-form";
import OLMap from "../components/OLMap";
import type { CriticalConflictsRequest, TantalisIdentifiers } from "../types/tantalis";
import { LoginLogoutButton } from "../components/button-auth";
import { useAuth } from "../auth/AuthContext";
import Snowfall from "react-snowfall";
import { useChristmasMode } from "../app/ChristmasModeContext";

// Only mounted once a user exists, so the initial state below always has their name and email.
const AuthenticatedLanding = ({ user }: { user: User }) => {
  const { christmasMode } = useChristmasMode();
  const idir_email = user.profile?.email ?? "";
  const idir_name = `${user.profile?.given_name ?? ""} ${user.profile?.family_name ?? ""}`.trim();

  const [formInputs, setFormInputs] = useState<FormInputs>(() => ({
    ...INITIAL_INPUTS,
    name: idir_name,
    email: idir_email,
  }));
  const [isShapePreviewEnabled, setIsShapePreviewEnabled] = useState(false);
  const [previewMessage, setPreviewMessage] = useState("");
  const [tantalisPreview, setTantalisPreview] = useState<TantalisIdentifiers | null>(null);
  const [shapeLoaded, setShapeLoaded] = useState(false);
  const [criticalConflictsRequest, setCriticalConflictsRequest] =
    useState<CriticalConflictsRequest | null>(null);
  const [isCriticalConflictsOpen, setIsCriticalConflictsOpen] = useState(false);

  const handlePolygonClick = useCallback((selection: TantalisIdentifiers): void => {
    setFormInputs((values) => ({
      ...values,
      source: "1",
      fileNumber: selection.fileNumber,
      dispositionId: selection.dispositionId,
      parcelId: selection.parcelId,
    }));
    setPreviewMessage("");
  }, []);

  const handlePreviewCriticalConflicts = useCallback((): void => {
    setCriticalConflictsRequest({ clickedAt: Date.now() });
    setIsCriticalConflictsOpen(true);
  }, []);

  const handleCloseCriticalConflicts = useCallback((): void => {
    setCriticalConflictsRequest(null);
    setIsCriticalConflictsOpen(false);
  }, []);

  return (
    <div className="landing-page">
      {christmasMode && (
        <Snowfall
          color="#b8e6ee"
          radius={[2.0, 5.0]}
          style={{
            position: "fixed",
            inset: 0,
            width: "100vw",
            height: "100vh",
            zIndex: 9999,
            pointerEvents: "none",
          }}
        />
      )}
      <ASTForm
        inputs={formInputs}
        onInputsChange={setFormInputs}
        isShapePreviewEnabled={isShapePreviewEnabled}
        onShapePreviewEnabledChange={setIsShapePreviewEnabled}
        previewMessage={previewMessage}
        onPreviewMessageChange={setPreviewMessage}
        onViewTantalis={setTantalisPreview}
        isShapeLoaded={shapeLoaded}
        isCriticalConflictsOpen={isCriticalConflictsOpen}
        onPreviewCriticalConflicts={handlePreviewCriticalConflicts}
        onClearCriticalConflicts={handleCloseCriticalConflicts}
        userInfo={user}
      />
      <OLMap
        christmasMode={christmasMode}
        onPolygonClick={handlePolygonClick}
        tantalisPreview={tantalisPreview}
        onShapeLoaded={setShapeLoaded}
        criticalConflictsRequest={criticalConflictsRequest}
        isCriticalConflictsOpen={isCriticalConflictsOpen}
        onCloseCriticalConflicts={handleCloseCriticalConflicts}
      />
    </div>
  );
};

const LandingPage = () => {
  const { user, isAuthenticated, isLoadingAuth } = useAuth();

  if (isLoadingAuth) {
    return <p>Loading authentication status...</p>;
  }

  if (!isAuthenticated || !user) {
    return (
      <div className="login-container">
        <LoginLogoutButton />
      </div>
    );
  }

  return <AuthenticatedLanding user={user} />;
};

export default LandingPage;