// MineTwinTypes.h — data shapes that mirror the JSON sent by spatial_server.py / sim_core.py.
// Positions here are in SIM units (metres, sim axes). AMineWorld converts them to Unreal space.
#pragma once

#include "CoreMinimal.h"
#include "MineTwinTypes.generated.h"

USTRUCT(BlueprintType)
struct FTruckState
{
	GENERATED_BODY()

	UPROPERTY(BlueprintReadOnly) int32 Id = -1;               // NOTE: truck id is a NUMBER in the JSON
	UPROPERTY(BlueprintReadOnly) FVector Position = FVector::ZeroVector;   // "position" (ground truth)
	UPROPERTY(BlueprintReadOnly) FVector Estimate = FVector::ZeroVector;   // "est" (Kalman estimate)
	UPROPERTY(BlueprintReadOnly) float AngleRad = 0.f;
	UPROPERTY(BlueprintReadOnly) float SpeedKmh = 0.f;
	UPROPERTY(BlueprintReadOnly) bool bLoaded = false;
	UPROPERTY(BlueprintReadOnly) FString OpState;
	UPROPERTY(BlueprintReadOnly) float PayloadTonnes = 0.f;
	UPROPERTY(BlueprintReadOnly) float MassKg = 0.f;
	UPROPERTY(BlueprintReadOnly) FString ConnectedTower;      // "" when null
	UPROPERTY(BlueprintReadOnly) float MpcAccel = 0.f;
	UPROPERTY(BlueprintReadOnly) float MpcSteerDeg = 0.f;
	UPROPERTY(BlueprintReadOnly) bool bHeld = false;          // added by twin_bridge.annotate()
	UPROPERTY(BlueprintReadOnly) FString TargetNode;          // added by twin_bridge.annotate(): zone it is driving to
};

USTRUCT(BlueprintType)
struct FTowerState
{
	GENERATED_BODY()

	UPROPERTY(BlueprintReadOnly) FString Id;                  // NOTE: tower id is a STRING in the JSON
	UPROPERTY(BlueprintReadOnly) FVector Position = FVector::ZeroVector;
	UPROPERTY(BlueprintReadOnly) float BatteryPct = 0.f;
	UPROPERTY(BlueprintReadOnly) bool bMoving = false;
	UPROPERTY(BlueprintReadOnly) bool bActive = true;
	UPROPERTY(BlueprintReadOnly) bool bAlive = true;
	UPROPERTY(BlueprintReadOnly) float HeadingDeg = 0.f;
	UPROPERTY(BlueprintReadOnly) float CommRadiusM = 0.f;
	UPROPERTY(BlueprintReadOnly) float SpeedMs = 0.f;
	UPROPERTY(BlueprintReadOnly) FString CurrentNode;
	UPROPERTY(BlueprintReadOnly) FString TargetNode;
	UPROPERTY(BlueprintReadOnly) FLinearColor Color = FLinearColor::White;
	UPROPERTY(BlueprintReadOnly) int32 TrucksInRange = 0;
	UPROPERTY(BlueprintReadOnly) TArray<int32> ConnectedTruckIds;
};

USTRUCT(BlueprintType)
struct FSimStats
{
	GENERATED_BODY()

	UPROPERTY(BlueprintReadOnly) float Timestamp = 0.f;
	UPROPERTY(BlueprintReadOnly) float AvgBatteryPct = 0.f;
	UPROPERTY(BlueprintReadOnly) int32 MovingTrucks = 0;
	UPROPERTY(BlueprintReadOnly) int32 TruckCount = 0;
	UPROPERTY(BlueprintReadOnly) int32 TowerCount = 0;
	UPROPERTY(BlueprintReadOnly) bool bPaused = false;        // from frame["twin"]
	UPROPERTY(BlueprintReadOnly) float SimSpeed = 1.f;        // from frame["twin"]
};

USTRUCT(BlueprintType)
struct FRoadPolyline
{
	GENERATED_BODY()
	UPROPERTY(BlueprintReadOnly) TArray<FVector> Points;
};

USTRUCT(BlueprintType)
struct FMapData
{
	GENERATED_BODY()

	UPROPERTY(BlueprintReadOnly) bool bReceived = false;
	UPROPERTY(BlueprintReadOnly) int32 Version = 0;           // bumps every time an init arrives
	UPROPERTY(BlueprintReadOnly) TMap<FString, FVector> Nodes;
	UPROPERTY(BlueprintReadOnly) TArray<FRoadPolyline> Roads;
	UPROPERTY(BlueprintReadOnly) TArray<FString> LoadZones;
	UPROPERTY(BlueprintReadOnly) TArray<FString> DumpZones;
	UPROPERTY(BlueprintReadOnly) float CommRadius = 0.f;
	UPROPERTY(BlueprintReadOnly) FVector BoundsMin = FVector::ZeroVector;
	UPROPERTY(BlueprintReadOnly) FVector BoundsMax = FVector::ZeroVector;
};

// Heightfield sampled from sim_core's terrain function (new "terrain" message, see twin_bridge.py).
USTRUCT(BlueprintType)
struct FTerrainGrid
{
	GENERATED_BODY()

	UPROPERTY(BlueprintReadOnly) bool bReceived = false;
	UPROPERTY(BlueprintReadOnly) int32 Version = 0;
	UPROPERTY(BlueprintReadOnly) int32 NX = 0;
	UPROPERTY(BlueprintReadOnly) int32 NY = 0;
	UPROPERTY(BlueprintReadOnly) float X0 = 0.f;
	UPROPERTY(BlueprintReadOnly) float Y0 = 0.f;
	UPROPERTY(BlueprintReadOnly) float DX = 1.f;
	UPROPERTY(BlueprintReadOnly) float DY = 1.f;
	UPROPERTY(BlueprintReadOnly) TArray<float> Heights;      // row-major: index = j*NX + i

	float At(int32 I, int32 J) const { return Heights[FMath::Clamp(J, 0, NY - 1) * NX + FMath::Clamp(I, 0, NX - 1)]; }

	// Bilinear height at a sim-space (x,y). Returns false if no grid.
	bool Sample(float X, float Y, float& OutZ) const
	{
		if (!bReceived || NX < 2 || NY < 2 || Heights.Num() < NX * NY) return false;
		const float FI = (X - X0) / DX, FJ = (Y - Y0) / DY;
		const int32 I = FMath::FloorToInt(FI), J = FMath::FloorToInt(FJ);
		const float A = FI - I, B = FJ - J;
		OutZ = FMath::Lerp(FMath::Lerp(At(I, J), At(I + 1, J), A), FMath::Lerp(At(I, J + 1), At(I + 1, J + 1), A), B);
		return true;
	}
};
