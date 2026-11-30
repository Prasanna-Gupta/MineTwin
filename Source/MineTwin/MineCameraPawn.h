// MineCameraPawn.h — RTS-style operator camera. WASD/arrows pan, Q/E rotate, wheel zoom,
// right-mouse drag to orbit, F to follow the selected truck/tower.
#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Pawn.h"
#include "MineCameraPawn.generated.h"

class USpringArmComponent;
class UCameraComponent;

UCLASS()
class MINETWIN_API AMineCameraPawn : public APawn
{
	GENERATED_BODY()

public:
	AMineCameraPawn();
	virtual void Tick(float DeltaSeconds) override;

	UFUNCTION(BlueprintCallable, Category = "Camera") void SetZoom(float ArmLength);
	UFUNCTION(BlueprintCallable, Category = "Camera") void Zoom(float Steps);          // +in / -out
	UFUNCTION(BlueprintCallable, Category = "Camera") void Follow(AActor* Target, bool bCloseUp);
	UFUNCTION(BlueprintCallable, Category = "Camera") void StopFollowing() { FollowTarget.Reset(); }
	UFUNCTION(BlueprintPure, Category = "Camera") bool IsFollowing() const { return FollowTarget.IsValid(); }

	UPROPERTY(EditAnywhere, Category = "Camera") float MinArm = 2500.f;
	UPROPERTY(EditAnywhere, Category = "Camera") float MaxArm = 400000.f;
	UPROPERTY(EditAnywhere, Category = "Camera") float PanSpeedFactor = 1.0f;   // pan speed = arm length * factor per second
	UPROPERTY(EditAnywhere, Category = "Camera") float RotateSpeed = 90.f;      // deg/s for Q/E

protected:
	UPROPERTY(VisibleAnywhere) TObjectPtr<USceneComponent> Root;
	UPROPERTY(VisibleAnywhere) TObjectPtr<USpringArmComponent> Arm;
	UPROPERTY(VisibleAnywhere) TObjectPtr<UCameraComponent> Camera;

private:
	float DesiredArm = 60000.f;
	float Yaw = 0.f;
	float Pitch = -55.f;
	TWeakObjectPtr<AActor> FollowTarget;
};
