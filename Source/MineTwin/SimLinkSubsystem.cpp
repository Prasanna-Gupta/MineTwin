// SimLinkSubsystem.cpp
#include "SimLinkSubsystem.h"

#include "WebSocketsModule.h"
#include "IWebSocket.h"
#include "Dom/JsonObject.h"
#include "Dom/JsonValue.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonWriter.h"
#include "Serialization/JsonSerializer.h"
#include "Policies/CondensedJsonPrintPolicy.h"
#include "Engine/GameInstance.h"
#include "Modules/ModuleManager.h"

DEFINE_LOG_CATEGORY_STATIC(LogSimLink, Log, All);

// ─────────────────────────────────────────────────────────────────────────────
//  Small JSON helpers (tolerant: wrong/missing fields fall back to defaults)
// ─────────────────────────────────────────────────────────────────────────────
namespace SimJson
{
	static bool ToVec(const TSharedPtr<FJsonValue>& V, FVector& Out)
	{
		if (!V.IsValid() || V->Type != EJson::Array) return false;
		const TArray<TSharedPtr<FJsonValue>>& A = V->AsArray();
		if (A.Num() < 2) return false;
		Out.X = A[0]->Type == EJson::Number ? A[0]->AsNumber() : 0.0;
		Out.Y = A[1]->Type == EJson::Number ? A[1]->AsNumber() : 0.0;
		Out.Z = (A.Num() > 2 && A[2]->Type == EJson::Number) ? A[2]->AsNumber() : 0.0;
		return true;
	}

	static bool Vec(const TSharedPtr<FJsonObject>& O, const TCHAR* Key, FVector& Out)
	{
		return O.IsValid() && ToVec(O->TryGetField(Key), Out);
	}

	static double Num(const TSharedPtr<FJsonObject>& O, const TCHAR* Key, double Default = 0.0)
	{
		if (!O.IsValid()) return Default;
		const TSharedPtr<FJsonValue> V = O->TryGetField(Key);
		if (!V.IsValid()) return Default;
		if (V->Type == EJson::Number) return V->AsNumber();
		if (V->Type == EJson::Boolean) return V->AsBool() ? 1.0 : 0.0;
		return Default;
	}

	static bool Bool(const TSharedPtr<FJsonObject>& O, const TCHAR* Key, bool Default = false)
	{
		if (!O.IsValid()) return Default;
		const TSharedPtr<FJsonValue> V = O->TryGetField(Key);
		if (!V.IsValid()) return Default;
		if (V->Type == EJson::Boolean) return V->AsBool();
		if (V->Type == EJson::Number) return V->AsNumber() != 0.0;
		return Default;
	}

	static FString Str(const TSharedPtr<FJsonObject>& O, const TCHAR* Key)
	{
		if (!O.IsValid()) return FString();
		const TSharedPtr<FJsonValue> V = O->TryGetField(Key);
		if (!V.IsValid() || V->Type == EJson::Null) return FString();
		if (V->Type == EJson::String) return V->AsString();
		if (V->Type == EJson::Number) return FString::Printf(TEXT("%g"), V->AsNumber());
		if (V->Type == EJson::Boolean) return V->AsBool() ? TEXT("true") : TEXT("false");
		return FString();
	}

	static const TArray<TSharedPtr<FJsonValue>>* Arr(const TSharedPtr<FJsonObject>& O, const TCHAR* Key)
	{
		const TArray<TSharedPtr<FJsonValue>>* Out = nullptr;
		if (O.IsValid() && O->TryGetArrayField(Key, Out)) return Out;
		return nullptr;
	}

	static TSharedPtr<FJsonObject> Obj(const TSharedPtr<FJsonObject>& O, const TCHAR* Key)
	{
		const TSharedPtr<FJsonObject>* Out = nullptr;
		if (O.IsValid() && O->TryGetObjectField(Key, Out) && Out) return *Out;
		return nullptr;
	}

	static TArray<FString> StrArray(const TSharedPtr<FJsonObject>& O, const TCHAR* Key)
	{
		TArray<FString> Result;
		if (const TArray<TSharedPtr<FJsonValue>>* A = Arr(O, Key))
		{
			for (const TSharedPtr<FJsonValue>& V : *A)
			{
				if (!V.IsValid()) continue;
				if (V->Type == EJson::String) Result.Add(V->AsString());
				else if (V->Type == EJson::Number) Result.Add(FString::Printf(TEXT("%g"), V->AsNumber()));
			}
		}
		return Result;
	}
}

// ─────────────────────────────────────────────────────────────────────────────
//  Lifecycle
// ─────────────────────────────────────────────────────────────────────────────
void USimLinkSubsystem::Initialize(FSubsystemCollectionBase& Collection)
{
	Super::Initialize(Collection);
	FModuleManager::Get().LoadModuleChecked<FWebSocketsModule>(TEXT("WebSockets"));
	UE_LOG(LogSimLink, Log, TEXT("SimLink: subsystem ready"));
}

void USimLinkSubsystem::Deinitialize()
{
	Disconnect();
	Super::Deinitialize();
}

void USimLinkSubsystem::Connect(const FString& InUrl)
{
	Url = InUrl;
	bWantConnected = true;

	if (Socket.IsValid())
	{
		if (Socket->IsConnected()) return;
		Socket->OnConnected().Clear();
		Socket->OnConnectionError().Clear();
		Socket->OnClosed().Clear();
		Socket->OnMessage().Clear();
		Socket->Close();
		Socket.Reset();
	}

	// If the handshake is rejected because of the sub-protocol, change TEXT("ws") to FString().
	Socket = FWebSocketsModule::Get().CreateWebSocket(Url, TEXT("ws"));
	Socket->OnConnected().AddUObject(this, &USimLinkSubsystem::HandleConnected);
	Socket->OnConnectionError().AddUObject(this, &USimLinkSubsystem::HandleConnectionError);
	Socket->OnClosed().AddUObject(this, &USimLinkSubsystem::HandleClosed);
	Socket->OnMessage().AddUObject(this, &USimLinkSubsystem::HandleMessage);

	UE_LOG(LogSimLink, Log, TEXT("SimLink: connecting to %s"), *Url);
	Socket->Connect();
}

void USimLinkSubsystem::Disconnect()
{
	bWantConnected = false;
	if (UGameInstance* GI = GetGameInstance())
	{
		GI->GetTimerManager().ClearTimer(ReconnectTimer);
	}
	if (Socket.IsValid())
	{
		Socket->OnConnected().Clear();
		Socket->OnConnectionError().Clear();
		Socket->OnClosed().Clear();
		Socket->OnMessage().Clear();
		if (Socket->IsConnected()) Socket->Close();
		Socket.Reset();
	}
}

bool USimLinkSubsystem::IsConnected() const
{
	return Socket.IsValid() && Socket->IsConnected();
}

void USimLinkSubsystem::HandleConnected()
{
	UE_LOG(LogSimLink, Log, TEXT("SimLink: WebSocket connected"));
	AddLog(TEXT("Connected to simulation server"));
}

void USimLinkSubsystem::HandleConnectionError(const FString& Error)
{
	UE_LOG(LogSimLink, Warning, TEXT("SimLink: connection error: %s"), *Error);
	AddLog(FString::Printf(TEXT("Connection error: %s"), *Error));
	ScheduleReconnect();
}

void USimLinkSubsystem::HandleClosed(int32 StatusCode, const FString& Reason, bool bWasClean)
{
	// 1009 = message too big -> the init payload is over the client limit (keep max_points=100 in sim_core).
	UE_LOG(LogSimLink, Warning, TEXT("SimLink: closed (%d) %s"), StatusCode, *Reason);
	AddLog(FString::Printf(TEXT("Disconnected (%d) %s"), StatusCode, *Reason));
	ScheduleReconnect();
}

void USimLinkSubsystem::ScheduleReconnect()
{
	if (!bWantConnected) return;
	UGameInstance* GI = GetGameInstance();
	if (!GI) return;
	GI->GetTimerManager().SetTimer(ReconnectTimer, FTimerDelegate::CreateWeakLambda(this, [this]()
	{
		if (bWantConnected && !IsConnected()) Connect(Url);
	}), 2.0f, false);
}

// ─────────────────────────────────────────────────────────────────────────────
//  Incoming messages
// ─────────────────────────────────────────────────────────────────────────────
void USimLinkSubsystem::HandleMessage(const FString& Message)
{
	TSharedPtr<FJsonObject> Root;
	const TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Message);
	if (!FJsonSerializer::Deserialize(Reader, Root) || !Root.IsValid())
	{
		UE_LOG(LogSimLink, Warning, TEXT("SimLink: bad JSON (%d chars)"), Message.Len());
		return;
	}

	const FString Type = SimJson::Str(Root, TEXT("type"));
	// Envelope is {"type": ..., "data": {...}}; init_payload() may also put fields at the top level.
	TSharedPtr<FJsonObject> Data = SimJson::Obj(Root, TEXT("data"));
	if (!Data.IsValid()) Data = Root;

	if (Type == TEXT("telemetry"))            ParseTelemetry(Data);
	else if (Type == TEXT("init"))            ParseInit(Data);
	else if (Type == TEXT("terrain"))         ParseTerrain(Data);
	else if (Type == TEXT("ack"))             ParseAck(Data);
	else if (Data->HasField(TEXT("nodes")))   ParseInit(Data);
	else UE_LOG(LogSimLink, Verbose, TEXT("SimLink: ignoring message type '%s'"), *Type);
}

void USimLinkSubsystem::ParseInit(const TSharedPtr<FJsonObject>& Data)
{
	FMapData NewMap;
	NewMap.bReceived = true;
	NewMap.Version = Map.Version + 1;

	if (TSharedPtr<FJsonObject> Nodes = SimJson::Obj(Data, TEXT("nodes")))
	{
		for (const auto& Pair : Nodes->Values)
		{
			FVector P;
			if (SimJson::ToVec(Pair.Value, P)) NewMap.Nodes.Add([](const auto& K) -> FString { if constexpr (std::is_constructible_v<FString, decltype(K)>) return FString(K); else if constexpr (requires { K.ToString(); }) return K.ToString(); else return FString(*K); }(Pair.Key), P);
		}
	}

	if (const TArray<TSharedPtr<FJsonValue>>* Roads = SimJson::Arr(Data, TEXT("roads")))
	{
		for (const TSharedPtr<FJsonValue>& RoadVal : *Roads)
		{
			if (!RoadVal.IsValid()) continue;
			const TArray<TSharedPtr<FJsonValue>>* Pts = nullptr;
			TArray<TSharedPtr<FJsonValue>> Tmp;
			if (RoadVal->Type == EJson::Array) { Tmp = RoadVal->AsArray(); Pts = &Tmp; }
			else if (RoadVal->Type == EJson::Object) { Pts = SimJson::Arr(RoadVal->AsObject(), TEXT("points")); }
			if (!Pts) continue;

			FRoadPolyline Line;
			for (const TSharedPtr<FJsonValue>& PV : *Pts)
			{
				FVector P;
				if (SimJson::ToVec(PV, P)) Line.Points.Add(P);
			}
			if (Line.Points.Num() >= 2) NewMap.Roads.Add(MoveTemp(Line));
		}
	}

	NewMap.LoadZones = SimJson::StrArray(Data, TEXT("load_zones"));
	NewMap.DumpZones = SimJson::StrArray(Data, TEXT("dump_zones"));
	NewMap.CommRadius = SimJson::Num(Data, TEXT("comm_radius"), 0.0);

	if (TSharedPtr<FJsonObject> Bounds = SimJson::Obj(Data, TEXT("bounds")))
	{
		SimJson::Vec(Bounds, TEXT("min"), NewMap.BoundsMin);
		SimJson::Vec(Bounds, TEXT("max"), NewMap.BoundsMax);
	}
	if (NewMap.BoundsMin.Equals(NewMap.BoundsMax) && NewMap.Nodes.Num() > 0)
	{
		// No bounds sent: derive them from nodes.
		FBox Box(ForceInit);
		for (const auto& N : NewMap.Nodes) Box += N.Value;
		NewMap.BoundsMin = Box.Min;
		NewMap.BoundsMax = Box.Max;
	}

	Map = MoveTemp(NewMap);
	UE_LOG(LogSimLink, Log, TEXT("SimLink: init - %d nodes, %d roads, %d load zones, %d dump zones"),
		Map.Nodes.Num(), Map.Roads.Num(), Map.LoadZones.Num(), Map.DumpZones.Num());
	AddLog(FString::Printf(TEXT("Map received: %d nodes, %d roads"), Map.Nodes.Num(), Map.Roads.Num()));
}

void USimLinkSubsystem::ParseTerrain(const TSharedPtr<FJsonObject>& Data)
{
	FTerrainGrid G;
	G.NX = (int32)SimJson::Num(Data, TEXT("nx"));
	G.NY = (int32)SimJson::Num(Data, TEXT("ny"));
	G.X0 = SimJson::Num(Data, TEXT("x0"));
	G.Y0 = SimJson::Num(Data, TEXT("y0"));
	G.DX = SimJson::Num(Data, TEXT("dx"), 1.0);
	G.DY = SimJson::Num(Data, TEXT("dy"), 1.0);
	if (const TArray<TSharedPtr<FJsonValue>>* H = SimJson::Arr(Data, TEXT("h")))
	{
		G.Heights.Reserve(H->Num());
		for (const TSharedPtr<FJsonValue>& V : *H) G.Heights.Add(V.IsValid() && V->Type == EJson::Number ? V->AsNumber() : 0.f);
	}
	G.bReceived = G.NX >= 2 && G.NY >= 2 && G.Heights.Num() == G.NX * G.NY;
	G.Version = Terrain.Version + 1;
	Terrain = MoveTemp(G);
	UE_LOG(LogSimLink, Log, TEXT("SimLink: terrain %dx%d (%s)"), Terrain.NX, Terrain.NY, Terrain.bReceived ? TEXT("ok") : TEXT("INVALID"));
}

void USimLinkSubsystem::ParseTelemetry(const TSharedPtr<FJsonObject>& Data)
{
	TArray<FTruckState> NewTrucks;
	if (const TArray<TSharedPtr<FJsonValue>>* A = SimJson::Arr(Data, TEXT("trucks")))
	{
		NewTrucks.Reserve(A->Num());
		for (const TSharedPtr<FJsonValue>& V : *A)
		{
			if (!V.IsValid() || V->Type != EJson::Object) continue;
			const TSharedPtr<FJsonObject> O = V->AsObject();
			FTruckState T;
			T.Id = (int32)SimJson::Num(O, TEXT("id"), -1);
			SimJson::Vec(O, TEXT("position"), T.Position);
			SimJson::Vec(O, TEXT("est"), T.Estimate);
			T.AngleRad = SimJson::Num(O, TEXT("angle"));
			T.SpeedKmh = SimJson::Num(O, TEXT("speed_kmh"));
			T.bLoaded = SimJson::Bool(O, TEXT("loaded"));
			T.OpState = SimJson::Str(O, TEXT("op_state"));
			T.PayloadTonnes = SimJson::Num(O, TEXT("payload_tonnes"));
			T.MassKg = SimJson::Num(O, TEXT("mass_kg"));
			T.ConnectedTower = SimJson::Str(O, TEXT("connected_tower"));
			T.MpcAccel = SimJson::Num(O, TEXT("mpc_accel"));
			T.MpcSteerDeg = SimJson::Num(O, TEXT("mpc_steer_deg"));
			T.bHeld = SimJson::Bool(O, TEXT("held"));
			T.TargetNode = SimJson::Str(O, TEXT("target"));

			// Truck events (load / dump etc.) -> event log, once per event
			if (TSharedPtr<FJsonObject> Ev = SimJson::Obj(O, TEXT("event")))
			{
				const double EvT = SimJson::Num(Ev, TEXT("t"), -1.0);
				const double* Seen = LastEventTime.Find(T.Id);
				if (!Seen || !FMath::IsNearlyEqual(*Seen, EvT))
				{
					LastEventTime.Add(T.Id, EvT);
					AddLog(FString::Printf(TEXT("Truck %d: %s %.0f t at %s"), T.Id,
						*SimJson::Str(Ev, TEXT("type")), SimJson::Num(Ev, TEXT("tonnes")), *SimJson::Str(Ev, TEXT("node"))));
				}
			}
			NewTrucks.Add(MoveTemp(T));
		}
	}

	TArray<FTowerState> NewTowers;
	if (const TArray<TSharedPtr<FJsonValue>>* A = SimJson::Arr(Data, TEXT("towers")))
	{
		NewTowers.Reserve(A->Num());
		for (const TSharedPtr<FJsonValue>& V : *A)
		{
			if (!V.IsValid() || V->Type != EJson::Object) continue;
			const TSharedPtr<FJsonObject> O = V->AsObject();
			FTowerState W;
			W.Id = SimJson::Str(O, TEXT("id"));
			SimJson::Vec(O, TEXT("position"), W.Position);
			W.BatteryPct = SimJson::Num(O, TEXT("battery_pct"));
			W.bMoving = SimJson::Bool(O, TEXT("is_moving"));
			W.bActive = SimJson::Bool(O, TEXT("active"), true);
			W.bAlive = SimJson::Bool(O, TEXT("alive"), true);
			W.HeadingDeg = SimJson::Num(O, TEXT("heading_deg"));
			W.CommRadiusM = SimJson::Num(O, TEXT("comm_radius_m"));
			W.SpeedMs = SimJson::Num(O, TEXT("speed_ms"));
			W.CurrentNode = SimJson::Str(O, TEXT("current_node"));
			W.TargetNode = SimJson::Str(O, TEXT("target_node"));
			W.TrucksInRange = (int32)SimJson::Num(O, TEXT("trucks_in_range"));
			FVector C;
			if (SimJson::Vec(O, TEXT("color"), C))
			{
				if (C.GetMax() > 1.0) C /= 255.0;   // accept 0-1 or 0-255
				W.Color = FLinearColor(C.X, C.Y, C.Z, 1.f);
			}
			if (const TArray<TSharedPtr<FJsonValue>>* CT = SimJson::Arr(O, TEXT("connected_trucks")))
			{
				for (const TSharedPtr<FJsonValue>& CV : *CT)
				{
					if (CV.IsValid() && CV->Type == EJson::Object)
						W.ConnectedTruckIds.Add((int32)SimJson::Num(CV->AsObject(), TEXT("id"), -1));
				}
			}
			NewTowers.Add(MoveTemp(W));
		}
	}

	FSimStats NewStats;
	NewStats.Timestamp = SimJson::Num(Data, TEXT("timestamp"));
	if (TSharedPtr<FJsonObject> S = SimJson::Obj(Data, TEXT("stats")))
	{
		NewStats.AvgBatteryPct = SimJson::Num(S, TEXT("avg_battery_pct"));
		NewStats.MovingTrucks = (int32)SimJson::Num(S, TEXT("moving_trucks"));
		NewStats.TruckCount = (int32)SimJson::Num(S, TEXT("truck_count"), NewTrucks.Num());
		NewStats.TowerCount = (int32)SimJson::Num(S, TEXT("tower_count"), NewTowers.Num());
	}
	if (TSharedPtr<FJsonObject> Twin = SimJson::Obj(Data, TEXT("twin")))
	{
		NewStats.bPaused = SimJson::Bool(Twin, TEXT("paused"));
		NewStats.SimSpeed = SimJson::Num(Twin, TEXT("sim_speed"), 1.0);
	}

	Trucks = MoveTemp(NewTrucks);
	Towers = MoveTemp(NewTowers);
	Stats = NewStats;
	++FrameCount;
}

void USimLinkSubsystem::ParseAck(const TSharedPtr<FJsonObject>& Data)
{
	const bool bOk = SimJson::Bool(Data, TEXT("ok"));
	AddLog(FString::Printf(TEXT("%s %s id=%s  %s"), bOk ? TEXT("[OK]") : TEXT("[FAILED]"),
		*SimJson::Str(Data, TEXT("action")), *SimJson::Str(Data, TEXT("id")), *SimJson::Str(Data, TEXT("msg"))));
}

// ─────────────────────────────────────────────────────────────────────────────
//  Outgoing commands
// ─────────────────────────────────────────────────────────────────────────────
void USimLinkSubsystem::SendJson(const TSharedRef<FJsonObject>& Obj)
{
	if (!IsConnected())
	{
		AddLog(TEXT("Not connected - command not sent"));
		return;
	}
	FString Out;
	const TSharedRef<TJsonWriter<TCHAR, TCondensedJsonPrintPolicy<TCHAR>>> Writer =
		TJsonWriterFactory<TCHAR, TCondensedJsonPrintPolicy<TCHAR>>::Create(&Out);
	FJsonSerializer::Serialize(Obj, Writer);
	Socket->Send(Out);
	UE_LOG(LogSimLink, Log, TEXT("SimLink: sent %s"), *Out);
}

void USimLinkSubsystem::SendCommandNumber(const FString& Action, const FString& Id, float Value)
{
	TSharedRef<FJsonObject> O = MakeShared<FJsonObject>();
	O->SetStringField(TEXT("action"), Action);
	O->SetStringField(TEXT("id"), Id);
	O->SetNumberField(TEXT("value"), Value);
	SendJson(O);
}

void USimLinkSubsystem::SendCommandString(const FString& Action, const FString& Id, const FString& Value)
{
	TSharedRef<FJsonObject> O = MakeShared<FJsonObject>();
	O->SetStringField(TEXT("action"), Action);
	O->SetStringField(TEXT("id"), Id);
	O->SetStringField(TEXT("value"), Value);
	SendJson(O);
}

void USimLinkSubsystem::SendCommandBool(const FString& Action, const FString& Id, bool bValue)
{
	TSharedRef<FJsonObject> O = MakeShared<FJsonObject>();
	O->SetStringField(TEXT("action"), Action);
	O->SetStringField(TEXT("id"), Id);
	O->SetBoolField(TEXT("value"), bValue);
	SendJson(O);
}

void USimLinkSubsystem::SetPaused(bool bPaused)                         { SendCommandBool(TEXT("twin_pause"), TEXT(""), bPaused); }
void USimLinkSubsystem::SetSimParam(const FString& Key, float Value)    { SendCommandNumber(TEXT("twin_set_param"), Key, Value); }
void USimLinkSubsystem::HoldTruck(int32 TruckId, bool bHold)            { SendCommandBool(TEXT("twin_truck_hold"), FString::FromInt(TruckId), bHold); }
void USimLinkSubsystem::SendTruckTo(int32 TruckId, const FString& Node) { SendCommandString(TEXT("twin_truck_goto"), FString::FromInt(TruckId), Node); }
void USimLinkSubsystem::SetTowerActive(const FString& TowerId, bool b)  { SendCommandBool(TEXT("twin_tower_active"), TowerId, b); }
void USimLinkSubsystem::SendTowerTo(const FString& TowerId, const FString& Node) { SendCommandString(TEXT("twin_tower_goto"), TowerId, Node); }

// ─────────────────────────────────────────────────────────────────────────────
//  Queries
// ─────────────────────────────────────────────────────────────────────────────
bool USimLinkSubsystem::FindTruck(int32 TruckId, FTruckState& Out) const
{
	for (const FTruckState& T : Trucks) { if (T.Id == TruckId) { Out = T; return true; } }
	return false;
}

bool USimLinkSubsystem::FindTower(const FString& TowerId, FTowerState& Out) const
{
	for (const FTowerState& T : Towers) { if (T.Id == TowerId) { Out = T; return true; } }
	return false;
}

void USimLinkSubsystem::AddLog(const FString& Line)
{
	const FDateTime Now = FDateTime::Now();
	EventLog.Add(FString::Printf(TEXT("%02d:%02d:%02d  %s"), Now.GetHour(), Now.GetMinute(), Now.GetSecond(), *Line));
	while (EventLog.Num() > 12) EventLog.RemoveAt(0);
}

FString USimLinkSubsystem::GetEventLogText() const
{
	return FString::Join(EventLog, TEXT("\n"));
}
