// MineProps.h — scene props driven by sim activity: status lights at load zones, coal piles at dump zones.
#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "MineProps.generated.h"

class UStaticMeshComponent;
class UStaticMesh;
class UMaterialInstanceDynamic;

// Base: builds coloured parts from engine shapes (same material trick as the trucks).
UCLASS(Abstract)
class MINETWIN_API AMinePropBase : public AActor
{
	GENERATED_BODY()
public:
	AMinePropBase();
protected:
	virtual void BeginPlay() override;
	UStaticMeshComponent* AddShape(USceneComponent* Parent, const FName Name, UStaticMesh* Mesh, const FVector& Loc, const FVector& Scale, const FLinearColor& Color, const FRotator& Rot = FRotator::ZeroRotator);

	UPROPERTY(VisibleAnywhere) TObjectPtr<USceneComponent> Root;
	UPROPERTY() TArray<TObjectPtr<UStaticMeshComponent>> Shapes;
	TArray<FLinearColor> ShapeColors;
	UPROPERTY() TObjectPtr<UStaticMesh> CubeMesh;
	UPROPERTY() TObjectPtr<UStaticMesh> CylMesh;
	UPROPERTY() TObjectPtr<UStaticMesh> ConeMesh;
};

// Zone status light: a slim 4 m post with a lamp. Dim green when idle, pulsing amber while a truck is loading.
UCLASS(Blueprintable)
class MINETWIN_API AMineZoneLight : public AMinePropBase
{
	GENERATED_BODY()
public:
	AMineZoneLight();
	virtual void Tick(float DeltaSeconds) override;
	void SetWorking(bool bInWorking) { bWorking = bInWorking; }

private:
	UPROPERTY() TObjectPtr<UMaterialInstanceDynamic> LampMID;
	bool bWorking = false;
	float Blend = 0.f;
};

// Coal stockpile: a low, flat heap that grows a little with every dump at its zone.
UCLASS(Blueprintable)
class MINETWIN_API AMineStockpile : public AMinePropBase
{
	GENERATED_BODY()
public:
	AMineStockpile();
	virtual void Tick(float DeltaSeconds) override;

	void SetDumpCount(int32 Count);
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine") float MaxRadiusM = 8.f;

private:
	UPROPERTY() TObjectPtr<UStaticMeshComponent> Pile;
	FVector TargetScale = FVector(4.f, 4.f, 1.5f);
};
