// MineWorld.h — builds the mine (terrain, roads, zones) from the init/terrain messages and
// keeps one truck/tower actor per sim entity in sync with telemetry.
#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "MineTwinTypes.h"
#include "MineWorld.generated.h"

class UProceduralMeshComponent;
class UInstancedStaticMeshComponent;
class UMaterialInterface;
class USimLinkSubsystem;
class AMineTruck;
class AMineTower;
class AMineEntity;
class AMineZoneLight;
class AMineStockpile;

UCLASS(Blueprintable)
class MINETWIN_API AMineWorld : public AActor
{
	GENERATED_BODY()

public:
	AMineWorld();
	virtual void Tick(float DeltaSeconds) override;

	// ── settings (edit on the placed actor or in a BP child) ────────────────
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Link") FString ServerUrl = TEXT("ws://127.0.0.1:8765");
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Space") float WorldScale = 100.f;      // metres -> cm
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Space") bool bFlipY = false;           // set true if the map looks mirrored vs the web viewer
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Space") float TruckYawOffsetDeg = 0.f;  // set 90/-90/180 if trucks drive sideways
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Space") float EntityScale = 1.95f;       // trucks/towers size; [ and ] change it while playing
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Roads") float RoadWidthM = 10.f;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Roads") float RoadLiftM = 0.4f;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Visuals") TSubclassOf<AMineTruck> TruckClass;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Visuals") TSubclassOf<AMineTower> TowerClass;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Visuals") TObjectPtr<UMaterialInterface> GroundMaterial;   // should use Vertex Color
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Visuals") bool bShowLinks = true;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Visuals") bool bShowCommRadius = true;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Visuals") bool bShowMachines = true;   // excavators + coal piles

	// ── helpers used by controller / HUD ────────────────────────────────────
	UFUNCTION(BlueprintPure, Category = "Mine") FVector SimToWorld(const FVector& Sim) const;
	UFUNCTION(BlueprintPure, Category = "Mine") FVector WorldToSim(const FVector& World) const;
	UFUNCTION(BlueprintCallable, Category = "Mine") bool FindNearestNode(const FVector& WorldPos, bool bZonesOnly, FString& OutNodeId) const;
	UFUNCTION(BlueprintPure, Category = "Mine") AMineTruck* FindTruckActor(int32 TruckId) const;
	UFUNCTION(BlueprintPure, Category = "Mine") AMineTower* FindTowerActor(const FString& TowerId) const;
	UFUNCTION(BlueprintPure, Category = "Mine") bool IsMapBuilt() const { return BuiltMapVersion > 0; }
	UFUNCTION(BlueprintPure, Category = "Mine") float GetMapExtentWorld() const;
	UFUNCTION(BlueprintCallable, Category = "Mine") void FrameWholeMine() const { FitCamera(); }
	UFUNCTION(BlueprintCallable, Category = "Mine") void SetEntityScale(float NewScale);

	// Lit vertex-colour material made in the editor (Day 2 step 2). Used for ground + roads when present.
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Visuals") FString LitGroundMaterialPath = TEXT("/Game/Mine/M_VertexColor.M_VertexColor");
	void GetTruckIdsSorted(TArray<int32>& Out) const;

	// Day 4 look: sun angle and dust haze, applied at Play.
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Look") float SunPitchDeg = -32.f;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Look") float SunYawDeg = 35.f;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Look") bool bDustHaze = true;
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Mine|Look") float DustHazeDensity = 0.0006f;   // 0 = none, 0.002 = heavy

protected:
	virtual void BeginPlay() override;

private:
	USimLinkSubsystem* GetLink() const;
	void BuildFromMap();
	void BuildTerrain();
	void BuildFlatGround();
	void BuildRoads();
	void BuildZones();
	void SyncEntities();
	void DrawOverlays() const;
	float SimYawToWorld(float AngleRad) const;
	void GroundTilt(const FVector& WorldLoc, float YawDeg, float& OutPitch, float& OutRoll) const;
	void FitCamera() const;
	void SetupAtmosphere();

	UPROPERTY(VisibleAnywhere) TObjectPtr<USceneComponent> Root;
	UPROPERTY(VisibleAnywhere) TObjectPtr<UProceduralMeshComponent> GroundMesh;
	UPROPERTY(VisibleAnywhere) TObjectPtr<UProceduralMeshComponent> RoadMesh;
	UPROPERTY(VisibleAnywhere) TObjectPtr<UInstancedStaticMeshComponent> LoadZoneMarkers;
	UPROPERTY(VisibleAnywhere) TObjectPtr<UInstancedStaticMeshComponent> DumpZoneMarkers;
	UPROPERTY() TArray<TObjectPtr<USceneComponent>> ZoneLabels;

	UPROPERTY() TMap<int32, TObjectPtr<AMineTruck>> TruckActors;
	UPROPERTY() TMap<FString, TObjectPtr<AMineTower>> TowerActors;

	// Activity props (Day 5): status light per load zone, coal pile per dump zone.
	UPROPERTY() TMap<FString, TObjectPtr<AMineZoneLight>> ZoneLights;
	UPROPERTY() TMap<FString, TObjectPtr<AMineStockpile>> Stockpiles;
	TMap<FString, FVector> ZoneCentres;     // world space, on the terrain
	TMap<FString, int32> DumpCounts;
	TMap<int32, bool> TruckWasLoaded;
	void PlaceZoneProp(const FString& NodeId, const FVector& ZoneWorld, bool bLoadZone);
	void UpdateZoneActivity();

	FVector Origin = FVector::ZeroVector;   // sim-space point that becomes Unreal (0,0,0)
	int32 BuiltMapVersion = 0;
	int32 BuiltTerrainVersion = 0;
	bool bFlatGroundBuilt = false;
	double MapBuiltTime = 0.0;
	int32 LastFrame = -1;
};
