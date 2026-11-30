// MineEntity.h — visual puppets for trucks and towers. They only DISPLAY sim state; they never own it.
#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "MineTwinTypes.h"
#include "MineEntity.generated.h"

class UStaticMeshComponent;
class UStaticMesh;
class UTextRenderComponent;
class UBoxComponent;
class UMaterialInstanceDynamic;

UENUM(BlueprintType)
enum class EMineEntityKind : uint8 { Truck, Tower };

UCLASS(Abstract)
class MINETWIN_API AMineEntity : public AActor
{
	GENERATED_BODY()

public:
	AMineEntity();
	virtual void Tick(float DeltaSeconds) override;

	// Called by AMineWorld whenever a new telemetry frame arrives (world-space target).
	void SetTarget(const FVector& WorldLocation, float YawDeg, bool bSnap, float PitchDeg = 0.f, float RollDeg = 0.f);

	UFUNCTION(BlueprintCallable, Category = "Mine") void SetSelected(bool bInSelected);
	UFUNCTION(BlueprintPure, Category = "Mine") bool IsSelected() const { return bSelected; }
	UFUNCTION(BlueprintPure, Category = "Mine") EMineEntityKind GetKind() const { return Kind; }
	void SetBaseScale(float InScale) { BaseScale = InScale; }

	// Blueprint hook for polish (outline, sound, particles...)
	UFUNCTION(BlueprintImplementableEvent, Category = "Mine") void OnSelectionChanged(bool bNowSelected);

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine") float PositionInterpSpeed = 10.f;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine") float RotationInterpSpeed = 8.f;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine") float LabelHeight = 1400.f;
	// Look-ahead between telemetry frames (s): moves along the measured velocity so trucks glide instead of lagging/stuttering.
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine") float MaxPredictSeconds = 0.12f;

	// Map-view readability: beyond AutoScaleDistance the entity grows with camera distance
	// (up to MaxAutoScale x), so trucks and towers stay visible when the whole mine is on screen.
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|View") float AutoScaleDistance = 80000.f;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|View") float MaxAutoScale = 4.f;

	// Real 3D model (e.g. from Fab). If a static mesh exists at this path it replaces the block model;
	// it is auto-fitted to ModelFitSize (truck: length, tower: height), so import scale does not matter.
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Model") FString ModelMeshPath;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Model") float ModelFitSize = 1300.f;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Model") float ModelYawOffset = 0.f;   // 90/-90/180 if the model drives sideways

protected:
	virtual void BeginPlay() override;
	void SetBodyColor(const FLinearColor& BodyColor, const FLinearColor& AccentColor);
	void SetLabel(const FString& Text);

	// Extra coloured parts built from engine shapes (wheels, mast, battery bar...).
	UStaticMeshComponent* AddPart(const FName Name, UStaticMesh* Mesh, const FVector& Loc, const FVector& Scale, const FLinearColor& Color, const FRotator& Rot = FRotator::ZeroRotator);
	void SetPartColor(int32 PartIndex, const FLinearColor& Color);
	void SetPartsVisible(int32 FirstIndex, int32 Count, bool bVisible);

	// Loads ModelMeshPath into ModelMesh; returns true when a real model is in use.
	bool TryLoadModel();
	// Called after a model loaded; Top = model height in cm. Subclasses hide block parts and move status markers.
	virtual void OnModelLoaded(float Top) {}
	bool bUsingModel = false;

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly) TObjectPtr<USceneComponent> Root;
	UPROPERTY(VisibleAnywhere, BlueprintReadOnly) TObjectPtr<UBoxComponent> ClickBox;
	UPROPERTY(VisibleAnywhere, BlueprintReadOnly) TObjectPtr<UStaticMeshComponent> Body;
	UPROPERTY(VisibleAnywhere, BlueprintReadOnly) TObjectPtr<UStaticMeshComponent> Accent;
	UPROPERTY(VisibleAnywhere, BlueprintReadOnly) TObjectPtr<UTextRenderComponent> Label;
	UPROPERTY(VisibleAnywhere, BlueprintReadOnly) TObjectPtr<UStaticMeshComponent> ModelMesh;

	UPROPERTY() TObjectPtr<UMaterialInstanceDynamic> BodyMID;
	UPROPERTY() TObjectPtr<UMaterialInstanceDynamic> AccentMID;

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly) TArray<TObjectPtr<UStaticMeshComponent>> Parts;
	UPROPERTY() TArray<TObjectPtr<UMaterialInstanceDynamic>> PartMIDs;
	TArray<FLinearColor> PartColors;
	float BaseScale = -1.f;    // scale given at spawn (AMineWorld::EntityScale)

	EMineEntityKind Kind = EMineEntityKind::Truck;
	bool bSelected = false;
	bool bHasTarget = false;
	FVector TargetLocation = FVector::ZeroVector;
	float TargetYaw = 0.f;
	float TargetPitch = 0.f;
	float TargetRoll = 0.f;
	FVector Velocity = FVector::ZeroVector;   // cm/s, from the last two telemetry frames
	double TargetTime = 0.0;
};

UCLASS(Blueprintable)
class MINETWIN_API AMineTruck : public AMineEntity
{
	GENERATED_BODY()
public:
	AMineTruck();
	void ApplyState(const FTruckState& InState);

	UPROPERTY(BlueprintReadOnly, Category = "Mine") int32 TruckId = -1;
	UPROPERTY(BlueprintReadOnly, Category = "Mine") FTruckState State;
	virtual void Tick(float DeltaSeconds) override;

	// Dump animation: the bed tips up for DumpSeconds when the truck goes from loaded to empty.
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine") float DumpSeconds = 4.f;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine") float DumpAngleDeg = 50.f;
protected:
	virtual void BeginPlay() override;
	virtual void OnModelLoaded(float Top) override;
private:
	void PoseBed(float AngleDeg);
	TArray<TObjectPtr<USceneComponent>> BedParts;
	TArray<FTransform> BedRest;
	double DumpStart = -1.0;
	bool bSeenState = false;
	bool bWasLoaded = false;
};

UCLASS(Blueprintable)
class MINETWIN_API AMineTower : public AMineEntity
{
	GENERATED_BODY()
public:
	AMineTower();
	void ApplyState(const FTowerState& InState);

	UPROPERTY(BlueprintReadOnly, Category = "Mine") FString TowerId;
	UPROPERTY(BlueprintReadOnly, Category = "Mine") FTowerState State;

protected:
	virtual void OnModelLoaded(float Top) override;
private:
	int32 BatteryBarIndex = INDEX_NONE;
};
