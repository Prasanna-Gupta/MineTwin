// SimLinkSubsystem.h — the ONLY place that talks to spatial_server.py.
// Lives on the GameInstance, so nothing has to be placed in the level for the link to exist.
#pragma once

#include "CoreMinimal.h"
#include "Subsystems/GameInstanceSubsystem.h"
#include "TimerManager.h"
#include "MineTwinTypes.h"
#include "SimLinkSubsystem.generated.h"

class IWebSocket;
class FJsonObject;

UCLASS()
class MINETWIN_API USimLinkSubsystem : public UGameInstanceSubsystem
{
	GENERATED_BODY()

public:
	virtual void Initialize(FSubsystemCollectionBase& Collection) override;
	virtual void Deinitialize() override;

	// ── connection ──────────────────────────────────────────────────────────
	UFUNCTION(BlueprintCallable, Category = "SimLink")
	void Connect(const FString& InUrl = TEXT("ws://127.0.0.1:8765"));

	UFUNCTION(BlueprintCallable, Category = "SimLink")
	void Disconnect();

	UFUNCTION(BlueprintPure, Category = "SimLink")
	bool IsConnected() const;

	UFUNCTION(BlueprintPure, Category = "SimLink")
	FString GetUrl() const { return Url; }

	// ── commands (client -> server, envelope {action, value, id}) ───────────
	UFUNCTION(BlueprintCallable, Category = "SimLink|Commands")
	void SendCommandNumber(const FString& Action, const FString& Id, float Value);

	UFUNCTION(BlueprintCallable, Category = "SimLink|Commands")
	void SendCommandString(const FString& Action, const FString& Id, const FString& Value);

	UFUNCTION(BlueprintCallable, Category = "SimLink|Commands")
	void SendCommandBool(const FString& Action, const FString& Id, bool bValue);

	// Convenience wrappers (map to twin_bridge.py actions)
	UFUNCTION(BlueprintCallable, Category = "SimLink|Commands") void SetPaused(bool bPaused);
	UFUNCTION(BlueprintCallable, Category = "SimLink|Commands") void SetSimParam(const FString& Key, float Value);
	UFUNCTION(BlueprintCallable, Category = "SimLink|Commands") void HoldTruck(int32 TruckId, bool bHold);
	UFUNCTION(BlueprintCallable, Category = "SimLink|Commands") void SendTruckTo(int32 TruckId, const FString& NodeId);
	UFUNCTION(BlueprintCallable, Category = "SimLink|Commands") void SetTowerActive(const FString& TowerId, bool bActive);
	UFUNCTION(BlueprintCallable, Category = "SimLink|Commands") void SendTowerTo(const FString& TowerId, const FString& NodeId);

	// ── state (latest values; read every frame, never written by clients) ───
	const TArray<FTruckState>& GetTrucks() const { return Trucks; }
	const TArray<FTowerState>& GetTowers() const { return Towers; }
	const FMapData& GetMap() const { return Map; }
	const FTerrainGrid& GetTerrain() const { return Terrain; }
	const TArray<FString>& GetEventLog() const { return EventLog; }

	UFUNCTION(BlueprintPure, Category = "SimLink") FSimStats GetStats() const { return Stats; }
	UFUNCTION(BlueprintPure, Category = "SimLink") int32 GetFrameCount() const { return FrameCount; }
	UFUNCTION(BlueprintPure, Category = "SimLink") bool FindTruck(int32 TruckId, FTruckState& Out) const;
	UFUNCTION(BlueprintPure, Category = "SimLink") bool FindTower(const FString& TowerId, FTowerState& Out) const;
	UFUNCTION(BlueprintPure, Category = "SimLink") TArray<FString> GetLoadZones() const { return Map.LoadZones; }
	UFUNCTION(BlueprintPure, Category = "SimLink") TArray<FString> GetDumpZones() const { return Map.DumpZones; }
	UFUNCTION(BlueprintPure, Category = "SimLink") FString GetEventLogText() const;

	void AddLog(const FString& Line);

private:
	void HandleConnected();
	void HandleConnectionError(const FString& Error);
	void HandleClosed(int32 StatusCode, const FString& Reason, bool bWasClean);
	void HandleMessage(const FString& Message);
	void ScheduleReconnect();

	void ParseInit(const TSharedPtr<FJsonObject>& Data);
	void ParseTelemetry(const TSharedPtr<FJsonObject>& Data);
	void ParseTerrain(const TSharedPtr<FJsonObject>& Data);
	void ParseAck(const TSharedPtr<FJsonObject>& Data);

	void SendJson(const TSharedRef<FJsonObject>& Obj);

	TSharedPtr<IWebSocket> Socket;
	FString Url = TEXT("ws://127.0.0.1:8765");
	bool bWantConnected = false;
	FTimerHandle ReconnectTimer;

	FMapData Map;
	FTerrainGrid Terrain;
	TArray<FTruckState> Trucks;
	TArray<FTowerState> Towers;
	FSimStats Stats;
	int32 FrameCount = 0;

	TArray<FString> EventLog;
	TMap<int32, double> LastEventTime;   // de-duplicates truck "event" objects that repeat across frames
};
