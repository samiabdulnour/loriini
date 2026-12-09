#include "ProjectCommands.hpp"
#include "ApiCompat.hpp"
#include "Support.hpp"

// Design Options, Archicad 27 on. The same four headers, in the same order,
// as Tapir's DesignOptionCommands.cpp, which builds against every kit here.
#ifdef ServerMainVers_2700
#include "ACAPI/Result.hpp"
#include "ACAPI_Navigator.h"
#include "ACAPI/View.hpp"
#include "ACAPI/DesignOptionManager.hpp"
#endif

namespace Loriini {

namespace {

// Archicad's window type names, as the JSON side already spells them.
//
// Matched to Tapir's own vocabulary on purpose: the Python adapter already
// says "FloorPlan" and "Worksheet" in `ChangeWindow`, and a second spelling of
// the same idea is a second thing to get wrong.
bool ReadWindowType (const GS::UniString& name, API_WindowTypeID& into)
{
	if (name == "FloorPlan")		{ into = APIWind_FloorPlanID; return true; }
	if (name == "Worksheet")		{ into = APIWind_WorksheetID; return true; }
	if (name == "Detail")			{ into = APIWind_DetailID; return true; }
	if (name == "Layout")			{ into = APIWind_LayoutID; return true; }
	if (name == "Section")			{ into = APIWind_SectionID; return true; }
	if (name == "Elevation")		{ into = APIWind_ElevationID; return true; }
	if (name == "DocumentFrom3D")	{ into = APIWind_DocumentFrom3DID; return true; }
	if (name == "3D")				{ into = APIWind_3DModelID; return true; }
	return false;
}


GS::UniString WindowTypeName (API_WindowTypeID type)
{
	switch (type) {
		case APIWind_FloorPlanID:		return "FloorPlan";
		case APIWind_WorksheetID:		return "Worksheet";
		case APIWind_DetailID:			return "Detail";
		case APIWind_LayoutID:			return "Layout";
		case APIWind_SectionID:			return "Section";
		case APIWind_ElevationID:		return "Elevation";
		case APIWind_DocumentFrom3DID:	return "DocumentFrom3D";
		case APIWind_3DModelID:			return "3D";
		default:						return "Other";
	}
}


GS::ObjectState DatabaseState (const API_DatabaseInfo& database)
{
	GS::ObjectState identifier;
	identifier.Add ("guid", APIGuidToString (database.databaseUnId.elemSetId));

	GS::ObjectState state;
	state.Add ("databaseId", identifier);
	state.Add ("windowType", WindowTypeName (database.typeID));
	state.Add ("name", GS::UniString (database.name));
	state.Add ("referenceId", GS::UniString (database.ref));
	return state;
}

}		// namespace


// -- GetPlace -----------------------------------------------------------------
//
// The project location whole, as `API_PlaceInfo` holds it: where the project
// is, which way north lies, and -- the half Tapir's `GetGeoLocation` leaves
// out -- the clock Archicad keeps for a sun given by date. `timeZoneInMinutes`
// is that clock, east of Greenwich; `summerTime` is the daylight-saving flag
// the dialog's own date carries. Measured on the sample project (D135): with
// the zone at +180 minutes, a document asked for at 09:00 was drawn with the
// sun of 09:00 UTC+3, and the same request with `summerTime` on was drawn an
// hour earlier. Nothing here is written; the location is the project's own.

GS::String GetPlaceCommand::GetName () const		{ return "GetPlace"; }

GS::Optional<GS::UniString> GetPlaceCommand::GetInputParametersSchema () const
{
	return GS::NoValue;
}

GS::Optional<GS::UniString> GetPlaceCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"longitude": { "type": "number", "description": "Degrees east of Greenwich." },
			"latitude": { "type": "number", "description": "Degrees north of the equator." },
			"altitude": { "type": "number", "description": "Metres above sea level." },
			"north": { "type": "number", "description": "Archicad's north angle in radians, exactly as GetGeoLocation reports it." },
			"timeZoneInMinutes": { "type": "integer", "description": "The project location's time zone, in minutes east of Greenwich: the clock Archicad reads a sun date in." },
			"timeZoneOffset": { "type": "integer", "description": "Archicad's tie-breaker between zones with the same minutes; reported whole." },
			"summerTime": { "type": "boolean", "description": "Whether the location's own date has daylight saving in effect." },
			"date": {
				"type": "object",
				"description": "The date and time the project location keeps, as its dialog shows them.",
				"properties": {
					"year": { "type": "integer" },
					"month": { "type": "integer" },
					"day": { "type": "integer" },
					"hour": { "type": "integer" },
					"minute": { "type": "integer" },
					"second": { "type": "integer" }
				}
			},
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState GetPlaceCommand::Execute (const GS::ObjectState& /*parameters*/,
										  GS::ProcessControl& /*processControl*/) const
{
	API_PlaceInfo place = {};
	const GSErrCode err = Api::GetPlaceSets (&place);
	if (err != NoError) {
		return Failed ("Failed to read the project location.", err);
	}

	GS::ObjectState date;
	date.Add ("year", static_cast<Int32> (place.year));
	date.Add ("month", static_cast<Int32> (place.month));
	date.Add ("day", static_cast<Int32> (place.day));
	date.Add ("hour", static_cast<Int32> (place.hour));
	date.Add ("minute", static_cast<Int32> (place.minute));
	date.Add ("second", static_cast<Int32> (place.second));

	GS::ObjectState result;
	result.Add ("success", true);
	result.Add ("longitude", place.longitude);
	result.Add ("latitude", place.latitude);
	result.Add ("altitude", place.altitude);
	result.Add ("north", place.north);
	result.Add ("timeZoneInMinutes", static_cast<Int32> (place.timeZoneInMinutes));
	result.Add ("timeZoneOffset", static_cast<Int32> (place.timeZoneOffset));
	result.Add ("summerTime", place.sumTime);
	result.Add ("date", date);
	return result;
}


// -- GetCurrentDatabase -----------------------------------------------------

GS::String GetCurrentDatabaseCommand::GetName () const		{ return "GetCurrentDatabase"; }

GS::Optional<GS::UniString> GetCurrentDatabaseCommand::GetInputParametersSchema () const
{
	return GS::NoValue;
}

GS::Optional<GS::UniString> GetCurrentDatabaseCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"databaseId": { "type": "object", "properties": { "guid": { "type": "string" } } },
			"windowType": { "type": "string" },
			"name": { "type": "string" },
			"referenceId": { "type": "string" },
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState GetCurrentDatabaseCommand::Execute (const GS::ObjectState& /*parameters*/,
													GS::ProcessControl& /*processControl*/) const
{
	API_DatabaseInfo database = {};
	const GSErrCode err = Api::GetCurrentDatabase (&database);
	if (err != NoError) {
		return Failed ("Failed to read the current database.", err);
	}

	GS::ObjectState result = DatabaseState (database);
	result.Add ("success", true);
	return result;
}


// -- SetCurrentDatabase -----------------------------------------------------

GS::String SetCurrentDatabaseCommand::GetName () const		{ return "SetCurrentDatabase"; }

GS::Optional<GS::UniString> SetCurrentDatabaseCommand::GetInputParametersSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"databaseId": {
				"type": "object",
				"properties": { "guid": { "type": "string" } },
				"required": [ "guid" ]
			},
			"windowType": {
				"type": "string",
				"description": "Needed alongside the id: a database is identified by its type and its unique id together."
			},
			"floorIndex": {
				"type": "integer",
				"description": "For the floor plan, which storey to stand on."
			},
			"open": {
				"type": "boolean",
				"description": "Open the database's window first, as a double-click in the Project Map does, and move the database after. For a worksheet made through the API, which refuses the plain move until a person has opened it once."
			}
		},
		"additionalProperties": false
	})");
}

GS::Optional<GS::UniString> SetCurrentDatabaseCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"opened": { "type": "boolean" },
			"databaseId": { "type": "object" },
			"windowType": { "type": "string" },
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState SetCurrentDatabaseCommand::Execute (const GS::ObjectState& parameters,
													GS::ProcessControl& /*processControl*/) const
{
	// Started from where we are, so a caller naming only a floor index moves
	// storey without having to restate which database it is standing in.
	API_DatabaseInfo database = {};
	GSErrCode err = Api::GetCurrentDatabase (&database);
	if (err != NoError) {
		return Failed ("Failed to read the current database before changing it.", err);
	}

	GS::ObjectState identifier;
	if (parameters.Get ("databaseId", identifier)) {
		GS::UniString guid;
		if (!identifier.Get ("guid", guid)) {
			return Failed ("databaseId needs a guid.", APIERR_BADPARS);
		}
		database.databaseUnId.elemSetId = APIGuidFromString (guid.ToCStr ().Get ());
	}

	GS::UniString windowType;
	if (parameters.Get ("windowType", windowType)) {
		if (!ReadWindowType (windowType, database.typeID)) {
			return Failed ("Unknown windowType " + windowType + ".", APIERR_BADPARS);
		}
	}

	Int32 floor = 0;
	if (parameters.Get ("floorIndex", floor)) {
		database.index = floor;
	}

	// The 3D window is a window, not a database: it has no database of its
	// own to move to, and asked for as one Archicad accepted the move and
	// stayed on the floor plan (17 October 2026). So it is brought to the
	// front as a window, rebuilt so it shows the layers as they are now,
	// and the move is read back by the window's type.
	if (database.typeID == APIWind_3DModelID) {
		API_WindowInfo window = {};
		window.typeID = APIWind_3DModelID;
		err = Api::ChangeWindow (&window);
		if (err != NoError) {
			return Failed ("Archicad refused to bring the 3D window to the front.", err);
		}
		Api::RebuildFrontWindow (true);
		API_DatabaseInfo landed = {};
		err = Api::GetCurrentDatabase (&landed);
		if (err != NoError || landed.typeID != APIWind_3DModelID) {
			return Failed ("Archicad accepted the move to the 3D window and stayed where it was.",
						   err != NoError ? err : APIERR_GENERAL);
		}
		GS::ObjectState result = DatabaseState (landed);
		result.Add ("success", true);
		result.Add ("opened", true);
		return result;
	}

	// A worksheet made through the API refuses `APIDb_ChangeCurrentDatabaseID`
	// with APIERR_BADDATABASE until a person has opened it once, and a save or
	// a reopen does not lift that (D95). What a person does is open its
	// *window*, which is a different call: `APIDo_ChangeWindowID`, the one
	// the 3D export already uses to bring the 3D window to the front
	// (ModelCommands.cpp). Asked for with `open`, the window is opened first
	// and the move made after; whether Archicad takes it for a fresh
	// worksheet is for a live run to say, which is why it is asked for
	// rather than always done, and why the plain move is still tried first.
	bool open = false;
	bool opened = false;
	if (parameters.Get ("open", open) && open) {
		API_WindowInfo window = database;
		err = Api::ChangeWindow (&window);
		if (err != NoError) {
			return Failed ("Archicad refused to open that database's window.", err);
		}
		opened = true;
	}

	err = Api::ChangeCurrentDatabase (&database);
	if (err != NoError) {
		return Failed (opened ? "Archicad opened the window and still refused to move to that database."
							  : "Archicad refused to move to that database.", err);
	}

	// Read back rather than assumed. This command exists because Tapir's
	// `ChangeWindow` reports success and does not move (D40), so a version of
	// it that reports success without checking would be the same trap wearing
	// a different name.
	API_DatabaseInfo landed = {};
	err = Api::GetCurrentDatabase (&landed);
	if (err != NoError) {
		return Failed ("Moved, but could not confirm where to.", err);
	}
	if (landed.databaseUnId != database.databaseUnId) {
		return Failed ("Archicad accepted the move and stayed where it was.", APIERR_GENERAL);
	}

	GS::ObjectState result = DatabaseState (landed);
	result.Add ("success", true);
	result.Add ("opened", opened);
	return result;
}


// -- CreateWorksheet --------------------------------------------------------

GS::String CreateWorksheetCommand::GetName () const			{ return "CreateWorksheet"; }

GS::Optional<GS::UniString> CreateWorksheetCommand::GetInputParametersSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"name": { "type": "string" },
			"referenceId": { "type": "string" },
			"makeCurrent": {
				"type": "boolean",
				"description": "Stand in the new worksheet straight away, so the same run can draw into it. Default true, which is the point of the command."
			}
		},
		"required": [ "name" ],
		"additionalProperties": false
	})");
}

GS::Optional<GS::UniString> CreateWorksheetCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"databaseId": { "type": "object", "properties": { "guid": { "type": "string" } } },
			"isCurrent": { "type": "boolean" },
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState CreateWorksheetCommand::Execute (const GS::ObjectState& parameters,
												 GS::ProcessControl& /*processControl*/) const
{
	GS::UniString name;
	if (!parameters.Get ("name", name) || name.IsEmpty ()) {
		return Failed ("A worksheet needs a name.", APIERR_BADPARS);
	}

	API_DatabaseInfo database = {};
	database.typeID = APIWind_WorksheetID;
	CopyName (name, database.name);

	GS::UniString referenceId;
	if (parameters.Get ("referenceId", referenceId) && !referenceId.IsEmpty ()) {
		CopyName (referenceId, database.ref);
	}

	// Not undoable, on purpose. The kit documents `APIDb_NewDatabaseID` as a
	// non-undoable data structure modifier, and inside an undo scope it
	// answers APIERR_REFUSEDCMD (-2130312312) -- measured on 11 September
	// 2026 against the Kogarah solar study, the same refusal the 3D Document
	// command met on its first live run. A worksheet a run abandons is deleted
	// in the Navigator, as a document is.
	GSErrCode err = Api::NewDatabase (&database);
	if (err != NoError) {
		return Failed ("Failed to create the worksheet.", err);
	}

	// Becoming current is the whole reason this exists rather than Tapir's
	// `CreateWorksheets`. A worksheet made and not entered cannot be drawn
	// into in the same session: -2130313110, before and after `RebuildView`.
	bool makeCurrent = true;
	parameters.Get ("makeCurrent", makeCurrent);

	bool isCurrent = false;
	if (makeCurrent) {
		err = Api::ChangeCurrentDatabase (&database);
		if (err != NoError) {
			return Failed ("The worksheet was created but could not be entered, so nothing "
						   "can be drawn into it yet.", err);
		}
		isCurrent = true;
	}

	GS::ObjectState identifier;
	identifier.Add ("guid", APIGuidToString (database.databaseUnId.elemSetId));

	GS::ObjectState result = Succeeded ();
	result.Add ("databaseId", identifier);
	result.Add ("isCurrent", isCurrent);
	return result;
}


// -- ActivateLayerCombination -----------------------------------------------

GS::String ActivateLayerCombinationCommand::GetName () const		{ return "ActivateLayerCombination"; }

GS::Optional<GS::UniString> ActivateLayerCombinationCommand::GetInputParametersSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"name": { "type": "string", "description": "The layer combination's name, as Layer Settings shows it." }
		},
		"required": [ "name" ],
		"additionalProperties": false
	})");
}

GS::Optional<GS::UniString> ActivateLayerCombinationCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"index": { "type": "integer" },
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState ActivateLayerCombinationCommand::Execute (const GS::ObjectState& parameters,
														  GS::ProcessControl& /*processControl*/) const
{
	GS::UniString name;
	if (!parameters.Get ("name", name) || name.IsEmpty ()) {
		return Failed ("A layer combination needs a name.", APIERR_BADPARS);
	}

	API_Attr_Head head = {};
	head.typeID = API_LayerCombID;
	GS::UniString held;
	CopyAttributeName (name, head, held);

	GSErrCode err = ACAPI_Attribute_Search (&head);
	if (err != NoError) {
		return Failed ("No layer combination named '" + name + "' in this project.", err);
	}

	err = Api::ChangeCurrentLayerCombination (&head.index);
	if (err != NoError) {
		return Failed ("Found '" + name + "' but Archicad would not activate it.", err);
	}

	GS::ObjectState result = Succeeded ();
	result.Add ("index", Api::AttributeIndexToInt (head.index));
	return result;
}


// -- ModifyLayers -----------------------------------------------------------

GS::String ModifyLayersCommand::GetName () const		{ return "ModifyLayers"; }

GS::Optional<GS::UniString> ModifyLayersCommand::GetInputParametersSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"layers": {
				"type": "array",
				"items": {
					"type": "object",
					"properties": {
						"name": { "type": "string" },
						"isHidden": { "type": "boolean" },
						"isLocked": { "type": "boolean" },
						"isWireframe": { "type": "boolean" }
					},
					"required": [ "name" ]
				},
				"minItems": 1
			}
		},
		"required": [ "layers" ],
		"additionalProperties": false
	})");
}

GS::Optional<GS::UniString> ModifyLayersCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"changed": { "type": "integer" },
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState ModifyLayersCommand::Execute (const GS::ObjectState& parameters,
											  GS::ProcessControl& /*processControl*/) const
{
	GS::Array<GS::ObjectState> wanted;
	if (!parameters.Get ("layers", wanted) || wanted.IsEmpty ()) {
		return Failed ("Nothing to change: 'layers' is empty.", APIERR_BADPARS);
	}

	Int32 changed = 0;
	GS::UniString failureText;
	GSErrCode failure = NoError;

	const GSErrCode err = ACAPI_CallUndoableCommand ("Change layer visibility", [&] () -> GSErrCode {
		for (const GS::ObjectState& one : wanted) {
			GS::UniString name;
			if (!one.Get ("name", name) || name.IsEmpty ()) {
				failure = APIERR_BADPARS;
				failureText = "Every layer needs a name.";
				return APIERR_BADPARS;
			}

			API_Attribute layer = {};
			layer.header.typeID = API_LayerID;
			GS::UniString held;
			CopyAttributeName (name, layer.header, held);

			GSErrCode step = ACAPI_Attribute_Search (&layer.header);
			if (step != NoError) {
				failure = step;
				failureText = "No layer named '" + name + "' in this project.";
				return step;
			}
			step = ACAPI_Attribute_Get (&layer);
			if (step != NoError) {
				failure = step;
				failureText = "Found '" + name + "' but could not read it.";
				return step;
			}

			// Read, flip the named bits, write. Only what the caller asked
			// about moves: a layer's locked state is nobody's business when
			// the caller only spoke about visibility, and D59's workaround
			// rewrote all of it every time.
			bool flag = false;
			if (one.Get ("isHidden", flag)) {
				layer.header.flags = static_cast<short> (flag ? (layer.header.flags | APILay_Hidden)
														   : (layer.header.flags & ~APILay_Hidden));
			}
			if (one.Get ("isLocked", flag)) {
				layer.header.flags = static_cast<short> (flag ? (layer.header.flags | APILay_Locked)
														   : (layer.header.flags & ~APILay_Locked));
			}
			if (one.Get ("isWireframe", flag)) {
				layer.header.flags = static_cast<short> (flag ? (layer.header.flags | APILay_ForceToWire)
														   : (layer.header.flags & ~APILay_ForceToWire));
			}

			step = ACAPI_Attribute_Modify (&layer, nullptr);
			if (step != NoError) {
				failure = step;
				failureText = "Archicad refused to change layer '" + name + "'.";
				return step;
			}
			++changed;
		}
		return NoError;
	});

	if (err != NoError) {
		return Failed (failureText.IsEmpty () ? GS::UniString ("Failed to change the layers.") : failureText,
					   failure != NoError ? failure : err);
	}

	GS::ObjectState result = Succeeded ();
	result.Add ("changed", changed);
	return result;
}



// -- GetGraphicOverrideCombinations -----------------------------------------

GS::String GetGraphicOverrideCombinationsCommand::GetName () const		{ return "GetGraphicOverrideCombinations"; }

GS::Optional<GS::UniString> GetGraphicOverrideCombinationsCommand::GetInputParametersSchema () const
{
	return GS::NoValue;
}

GS::Optional<GS::UniString> GetGraphicOverrideCombinationsCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"combinations": {
				"type": "array",
				"items": {
					"type": "object",
					"properties": { "guid": { "type": "string" }, "name": { "type": "string" } }
				}
			},
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState GetGraphicOverrideCombinationsCommand::Execute (const GS::ObjectState& /*parameters*/,
																GS::ProcessControl& /*processControl*/) const
{
	GS::Array<API_Guid> guids;
	const GSErrCode err = Api::GetOverrideCombinationList (guids);
	if (err != NoError) {
		return Failed ("Failed to list the graphic override combinations.", err);
	}

	GS::Array<GS::ObjectState> combinations;
	for (const API_Guid& guid : guids) {
		API_OverrideCombination combination;
		combination.guid = guid;
		if (Api::GetOverrideCombination (combination) != NoError) {
			continue;
		}
		GS::ObjectState one;
		one.Add ("guid", APIGuidToString (guid));
		one.Add ("name", combination.name);
		combinations.Push (one);
	}

	GS::ObjectState result = Succeeded ();
	result.Add ("combinations", combinations);
	return result;
}

// -- RenameAttributes -------------------------------------------------------
//
// One attribute at a time, each by its type and its present name. Read whole
// -- the header, then the definition with every handle it owns -- and written
// back with only the name changed, so a combination keeps its layer states, a
// composite its skins and a fill its pattern. The extended definition first,
// which is the one fills and profiles need; the plain one where a type has no
// extended one. A name that is not there, or one already taken, is reported
// for that attribute and the rest go on: one stale line in a long list should
// cost that line. All of it is one undo step.

namespace {

API_AttrTypeID AttributeTypeNamed (const GS::UniString& word)
{
	if (word == "Layer")				return API_LayerID;
	if (word == "Line")					return API_LinetypeID;
	if (word == "Fill")					return API_FilltypeID;
	if (word == "Composite")			return API_CompWallID;
	if (word == "Surface")				return API_MaterialID;
	if (word == "LayerCombination")		return API_LayerCombID;
	if (word == "ZoneCategory")			return API_ZoneCatID;
	if (word == "Profile")				return API_ProfileID;
	if (word == "PenTable")				return API_PenTableID;
	if (word == "MEPSystem")			return API_MEPSystemID;
	if (word == "OperationProfile")		return API_OperationProfileID;
	if (word == "BuildingMaterial")		return API_BuildingMaterialID;
	return API_ZombieAttrID;
}

GSErrCode RenameOne (API_AttrTypeID type, const GS::UniString& name, const GS::UniString& newName)
{
	API_Attribute attribute = {};
	attribute.header.typeID = type;
	GS::UniString held;
	CopyAttributeName (name, attribute.header, held);

	GSErrCode err = ACAPI_Attribute_Search (&attribute.header);
	if (err != NoError) {
		return err;
	}
	err = ACAPI_Attribute_Get (&attribute);
	if (err != NoError) {
		return err;
	}

	GS::UniString renamed;
	CopyAttributeName (newName, attribute.header, renamed);

	API_AttributeDefExt extended = {};
	if (ACAPI_Attribute_GetDefExt (type, attribute.header.index, &extended) == NoError) {
		err = ACAPI_Attribute_ModifyExt (&attribute, &extended);
		ACAPI_DisposeAttrDefsHdlsExt (&extended);
	} else {
		API_AttributeDef plain = {};
		if (ACAPI_Attribute_GetDef (type, attribute.header.index, &plain) == NoError) {
			err = ACAPI_Attribute_Modify (&attribute, &plain);
			ACAPI_DisposeAttrDefsHdls (&plain);
		} else {
			err = ACAPI_Attribute_Modify (&attribute, nullptr);
		}
	}

	// A surface's texture location is allocated by the read and is the
	// caller's to free.
	if (type == API_MaterialID && attribute.material.texture.fileLoc != nullptr) {
		delete attribute.material.texture.fileLoc;
		attribute.material.texture.fileLoc = nullptr;
	}
	return err;
}

} // namespace

GS::String RenameAttributesCommand::GetName () const		{ return "RenameAttributes"; }

GS::Optional<GS::UniString> RenameAttributesCommand::GetInputParametersSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"attributes": {
				"type": "array",
				"items": {
					"type": "object",
					"properties": {
						"attributeType": {
							"type": "string",
							"enum": [ "Layer", "Line", "Fill", "Composite", "Surface", "LayerCombination",
									  "ZoneCategory", "Profile", "PenTable", "MEPSystem",
									  "OperationProfile", "BuildingMaterial" ]
						},
						"name": { "type": "string", "minLength": 1 },
						"newName": { "type": "string", "minLength": 1 }
					},
					"required": [ "attributeType", "name", "newName" ],
					"additionalProperties": false
				},
				"minItems": 1
			}
		},
		"required": [ "attributes" ],
		"additionalProperties": false
	})");
}

GS::Optional<GS::UniString> RenameAttributesCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"renamed": { "type": "integer" },
			"results": { "type": "array" },
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState RenameAttributesCommand::Execute (const GS::ObjectState& parameters,
												  GS::ProcessControl& /*processControl*/) const
{
	GS::Array<GS::ObjectState> wanted;
	if (!parameters.Get ("attributes", wanted) || wanted.IsEmpty ()) {
		return Failed ("Nothing to rename: 'attributes' is empty.", APIERR_BADPARS);
	}

	Int32 renamed = 0;
	GS::Array<GS::ObjectState> results;
	const GSErrCode err = ACAPI_CallUndoableCommand ("Rename attributes", [&] () -> GSErrCode {
		for (const GS::ObjectState& one : wanted) {
			GS::UniString word, name, newName;
			one.Get ("attributeType", word);
			one.Get ("name", name);
			one.Get ("newName", newName);

			GS::ObjectState result;
			const API_AttrTypeID type = AttributeTypeNamed (word);
			GSErrCode step = NoError;
			if (type == API_ZombieAttrID || name.IsEmpty () || newName.IsEmpty ()) {
				step = APIERR_BADPARS;
			} else if (name != newName) {
				step = RenameOne (type, name, newName);
			}
			if (step == NoError) {
				++renamed;
				result.Add ("success", true);
			} else {
				result.Add ("success", false);
				GS::ObjectState problem;
				problem.Add ("code", static_cast<Int32> (step));
				const GS::UniString message = GS::UniString ("Could not rename ") + word + " '" + name + "'.";
				problem.Add ("message", message);
				result.Add ("error", problem);
			}
			results.Push (result);
		}
		return NoError;
	});

	if (err != NoError) {
		return Failed ("Archicad would not open the undo step to rename attributes.", err);
	}
	GS::ObjectState result = Succeeded ();
	result.Add ("renamed", renamed);
	result.Add ("results", results);
	return result;
}



// -- RenameDatabase ---------------------------------------------------------
//
// A section, elevation, detail or worksheet keeps its name and reference ID
// in its database. The Project Map's own rename answers success for these and
// changes nothing, so this goes to the database: read whole, the name and the
// ID changed where given, written back as one undo step.

GS::String RenameDatabaseCommand::GetName () const		{ return "RenameDatabase"; }

GS::Optional<GS::UniString> RenameDatabaseCommand::GetInputParametersSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"databaseId": {
				"type": "object",
				"properties": { "guid": { "type": "string" } },
				"required": [ "guid" ]
			},
			"windowType": {
				"type": "string",
				"enum": [ "Section", "Elevation", "Detail", "Worksheet", "Layout", "DocumentFrom3D" ]
			},
			"name": { "type": "string", "minLength": 1 },
			"referenceId": { "type": "string" }
		},
		"required": [ "databaseId", "windowType" ],
		"additionalProperties": false
	})");
}

GS::Optional<GS::UniString> RenameDatabaseCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"database": { "type": "object" },
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState RenameDatabaseCommand::Execute (const GS::ObjectState& parameters,
												GS::ProcessControl& /*processControl*/) const
{
	GS::ObjectState identifier;
	GS::UniString guid, windowType;
	if (!parameters.Get ("databaseId", identifier) || !identifier.Get ("guid", guid)) {
		return Failed ("databaseId needs a guid.", APIERR_BADPARS);
	}
	API_DatabaseInfo database = {};
	parameters.Get ("windowType", windowType);
	if (!ReadWindowType (windowType, database.typeID)) {
		return Failed ("Unknown windowType " + windowType + ".", APIERR_BADPARS);
	}
	database.databaseUnId.elemSetId = APIGuidFromString (guid.ToCStr ().Get ());

	GSErrCode err = Api::GetDatabaseInfo (&database);
	if (err != NoError) {
		return Failed ("No such database.", err);
	}

	GS::UniString name, referenceId;
	const bool hasName = parameters.Get ("name", name) && !name.IsEmpty ();
	const bool hasReference = parameters.Get ("referenceId", referenceId);
	if (hasName) {
		CopyName (name, database.name);
	}
	if (hasReference) {
		CopyName (referenceId, database.ref);
	}

	err = ACAPI_CallUndoableCommand ("Rename view", [&] () -> GSErrCode {
		return Api::ModifyDatabase (&database);
	});
	if (err != NoError) {
		return Failed ("Archicad would not rename that database.", err);
	}

	API_DatabaseInfo after = {};
	after.typeID = database.typeID;
	after.databaseUnId = database.databaseUnId;
	Api::GetDatabaseInfo (&after);
	GS::ObjectState result = Succeeded ();
	result.Add ("database", DatabaseState (after));
	return result;
}



// -- GetRenovationFilters ---------------------------------------------------

GS::String GetRenovationFiltersCommand::GetName () const		{ return "GetRenovationFilters"; }

GS::Optional<GS::UniString> GetRenovationFiltersCommand::GetInputParametersSchema () const
{
	return GS::NoValue;
}

GS::Optional<GS::UniString> GetRenovationFiltersCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"renovationFilters": {
				"type": "array",
				"items": {
					"type": "object",
					"properties": { "guid": { "type": "string" }, "name": { "type": "string" } }
				}
			},
			"actual": { "type": "string", "description": "The filter the floor plan shows now." },
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState GetRenovationFiltersCommand::Execute (const GS::ObjectState& /*parameters*/,
													  GS::ProcessControl& /*processControl*/) const
{
	GS::Array<API_Guid> guids;
	const GSErrCode err = Api::GetRenovationFilters (&guids);
	if (err != NoError) {
		return Failed ("Failed to list the renovation filters.", err);
	}

	// In the project's own order, which is the Renovation palette's: an
	// office that keeps its scenarios as filters numbers them there.
	GS::Array<GS::ObjectState> filters;
	for (const API_Guid& guid : guids) {
		GS::UniString name;
		if (Api::GetRenovationFilterName (&guid, &name) != NoError) {
			continue;
		}
		GS::ObjectState one;
		one.Add ("guid", APIGuidToString (guid));
		one.Add ("name", name);
		filters.Push (one);
	}

	GS::ObjectState result = Succeeded ();
	result.Add ("renovationFilters", filters);
	// So a caller that changes the filter can put it back.
	API_Guid actual = APINULLGuid;
	if (Api::GetActualRenovationFilter (&actual) == NoError) {
		result.Add ("actual", APIGuidToString (actual));
	}
	return result;
}

// -- SetRenovationFilter ----------------------------------------------------

GS::String SetRenovationFilterCommand::GetName () const		{ return "SetRenovationFilter"; }

GS::Optional<GS::UniString> SetRenovationFilterCommand::GetInputParametersSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"guid": { "type": "string", "description": "The filter, as GetRenovationFilters lists it." }
		},
		"additionalProperties": false,
		"required": ["guid"]
	})");
}

GS::Optional<GS::UniString> SetRenovationFilterCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"name": { "type": "string", "description": "What the palette calls the filter now shown." },
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState SetRenovationFilterCommand::Execute (const GS::ObjectState& parameters,
													 GS::ProcessControl& /*processControl*/) const
{
	GS::UniString text;
	if (!parameters.Get ("guid", text) || text.IsEmpty ()) {
		return Failed ("A renovation filter needs its guid.", APIERR_BADPARS);
	}
	const API_Guid wanted = APIGuidFromString (text.ToCStr ().Get ());

	// Checked against the project's own list first: Archicad's answer to a
	// guid it does not know is a bare error code, and the name is what a
	// person reads back.
	GS::Array<API_Guid> guids;
	if (Api::GetRenovationFilters (&guids) != NoError) {
		return Failed ("Failed to list the renovation filters.", APIERR_GENERAL);
	}
	bool known = false;
	for (const API_Guid& guid : guids) {
		if (guid == wanted) {
			known = true;
			break;
		}
	}
	if (!known) {
		return Failed ("No renovation filter with the guid '" + text + "' in this project.", APIERR_BADPARS);
	}
	GS::UniString name;
	if (Api::GetRenovationFilterName (&wanted, &name) != NoError) {
		name = text;
	}

	const GSErrCode err = Api::SetActualRenovationFilter (&wanted);
	if (err != NoError) {
		return Failed ("Found '" + name + "' but Archicad would not show it.", err);
	}

	GS::ObjectState result = Succeeded ();
	result.Add ("name", name);
	return result;
}

// -- SetViewDesignOptions ---------------------------------------------------
//
// Pins saved views to a Design Option Combination, or to the Main Model
// alone: what a renovation filter is to a view in Archicad 26, a combination
// is in 27 and later, where an office keeps its massing options as Design
// Options. Tapir's SetViewSettings has no field for it.
//
// The kit's API moved twice. 27 has it in ACAPI's inline v1 and changes a
// view through a Modifier; 28 moved it to ACAPI::DesignOptions and kept the
// Modifier; 29 dropped the Modifier for plain setters called inside an undo
// scope. Each branch below is the kit example's own (DesignOptions_Test).

GS::String SetViewDesignOptionsCommand::GetName () const		{ return "SetViewDesignOptions"; }

GS::Optional<GS::UniString> SetViewDesignOptionsCommand::GetInputParametersSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"navigatorItemIds": {
				"type": "array",
				"description": "The views, by their View Map navigator item guids.",
				"items": {
					"type": "object",
					"properties": { "guid": { "type": "string" } },
					"required": ["guid"]
				}
			},
			"combination": {
				"type": "string",
				"description": "The Design Option Combination, by guid or name. Blank: Main Model Only."
			}
		},
		"additionalProperties": false,
		"required": ["navigatorItemIds"]
	})");
}

GS::Optional<GS::UniString> SetViewDesignOptionsCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"name": { "type": "string", "description": "The combination the views now show; blank for Main Model Only." },
			"views": { "type": "integer" },
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState SetViewDesignOptionsCommand::Execute (const GS::ObjectState& parameters,
													  GS::ProcessControl& /*processControl*/) const
{
#ifdef ServerMainVers_2700
	GS::Array<GS::ObjectState> items;
	if (!parameters.Get ("navigatorItemIds", items) || items.IsEmpty ()) {
		return Failed ("Name at least one view by its navigator item guid.", APIERR_BADPARS);
	}
	GS::UniString wanted;
	parameters.Get ("combination", wanted);
	wanted.Trim ();

#if defined (ServerMainVers_2900)
	auto manager = ACAPI::DesignOptions::CreateDesignOptionManager ();
#elif defined (ServerMainVers_2800)
	auto manager = ACAPI::DesignOptions::v2::CreateDesignOptionManager ();
#else
	auto manager = ACAPI::v2::CreateDesignOptionManager ();
#endif
	if (manager.IsErr ()) {
		return Failed ("Archicad would not hand over its Design Options.", manager.UnwrapErr ().kind);
	}

#if defined (ServerMainVers_2900)
	const auto combinations = manager->GetDesignOptionCombinations ();
#else
	const auto combinations = manager->GetAvailableDesignOptionCombinations ();
#endif
	if (combinations.IsErr ()) {
		return Failed ("Failed to list the Design Option Combinations.", combinations.UnwrapErr ().kind);
	}
	const auto& all = combinations.Unwrap ();

	// By guid, or by name: the window offers names, and a guid is what a
	// name resolves to.
	size_t chosen = all.size ();
	GS::UniString chosenName;
	if (!wanted.IsEmpty ()) {
		const API_Guid wantedGuid = APIGuidFromString (wanted.ToCStr ().Get ());
		for (size_t i = 0; i < all.size (); ++i) {
			if (GSGuid2APIGuid (all[i].GetGuid ()) == wantedGuid || all[i].GetName () == wanted) {
				chosen = i;
				chosenName = all[i].GetName ();
				break;
			}
		}
		if (chosen == all.size ()) {
			return Failed ("No Design Option Combination '" + wanted + "' in this project.", APIERR_BADPARS);
		}
	}
	const bool mainModelOnly = chosen == all.size ();

	Int32 views = 0;
	for (const GS::ObjectState& item : items) {
		GS::UniString text;
		if (!item.Get ("guid", text) || text.IsEmpty ()) {
			return Failed ("Every view needs its navigator item guid.", APIERR_BADPARS);
		}
		const API_Guid itemGuid = APIGuidFromString (text.ToCStr ().Get ());
#if defined (ServerMainVers_2800)
		auto view = ACAPI::ModelViews::FindViewByGuid (itemGuid);
#else
		auto view = ACAPI::FindViewByGuid (itemGuid);
#endif
		if (view.IsErr ()) {
			return Failed ("No saved view with the navigator item guid '" + text + "'.", view.UnwrapErr ().kind);
		}
		auto settings = manager->GetDesignOptionCombinationSettingsOf (view.Unwrap ());
		if (settings.IsErr ()) {
			return Failed ("Archicad would not hand over the Design Options of the view '" + text + "'.",
						   settings.UnwrapErr ().kind);
		}

#if defined (ServerMainVers_2900)
		GSErrCode pinned = ACAPI_CallUndoableCommand ("Set the Design Options of a view", [&] () -> GSErrCode {
			const ACAPI::Result<void> done = mainModelOnly
				? settings->SetMainModelOnly ()
				: settings->SetStandardCombination (all[chosen]);
			return done.IsErr () ? done.UnwrapErr ().kind : NoError;
		});
#else
#if defined (ServerMainVers_2800)
		using Modifier = ACAPI::DesignOptions::DesignOptionCombinationViewSettings::Modifier;
#else
		using Modifier = ACAPI::DesignOptionCombinationViewSettings::Modifier;
#endif
		const ACAPI::Result<void> done = settings->Modify ([&] (Modifier& modifier) {
			if (mainModelOnly) {
				modifier.SetMainModelOnly ();
			} else {
				modifier.SetStandardCombination (all[chosen]);
			}
		});
		GSErrCode pinned = done.IsErr () ? done.UnwrapErr ().kind : NoError;
#endif
		if (pinned != NoError) {
			return Failed ("Archicad would not set the Design Options of the view '" + text + "'.", pinned);
		}
		++views;
	}

	GS::ObjectState result = Succeeded ();
	result.Add ("name", chosenName);
	result.Add ("views", views);
	return result;
#else
	UNUSED_PARAMETER (parameters);
	return Failed ("Design Options are Archicad 27's; this is an earlier Archicad.", APIERR_NOTSUPPORTED);
#endif
}



// -- SetProjectData / GetProjectData ----------------------------------------
//
// A text kept inside the project file, out of sight: an AddOnObject named
// "Loriini/<name>", saved with the .pln and sent to the server in Teamwork.
// The solar study keeps its verdicts here, every apartment's, so that an IFC
// export run long after reads them -- the hotlinked apartments' as well,
// whose zones the host cannot write a property onto (D185).

namespace {

GS::UniString StoredName (const GS::UniString& name)
{
	return "Loriini/" + name;
}

}

GS::String SetProjectDataCommand::GetName () const		{ return "SetProjectData"; }

GS::Optional<GS::UniString> SetProjectDataCommand::GetInputParametersSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"name": { "type": "string", "description": "What the text is kept under." },
			"content": { "type": "string", "description": "The text, JSON as a rule." }
		},
		"additionalProperties": false,
		"required": ["name", "content"]
	})");
}

GS::Optional<GS::UniString> SetProjectDataCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"created": { "type": "boolean" },
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState SetProjectDataCommand::Execute (const GS::ObjectState& parameters,
												GS::ProcessControl& /*processControl*/) const
{
	GS::UniString name;
	GS::UniString content;
	if (!parameters.Get ("name", name) || name.IsEmpty ()) {
		return Failed ("Project data needs a name.", APIERR_BADPARS);
	}
	parameters.Get ("content", content);

	const GS::UniString stored = StoredName (name);
	const auto utf8 = content.ToCStr (CC_UTF8);
	const char* bytes = utf8.Get ();
	GSHandle handle = nullptr;
	if (BMPtrToHandle (bytes, &handle, static_cast<GSSize> (strlen (bytes))) != NoError) {
		return Failed ("Out of memory for the project data.", APIERR_MEMFULL);
	}

	API_Guid guid = APINULLGuid;
	const bool known = ACAPI_AddOnObject_GetObjectGuidFromName (stored, &guid) == NoError && guid != APINULLGuid;
	const GSErrCode err = ACAPI_CallUndoableCommand ("Keep Loriini's data in the project", [&] () -> GSErrCode {
		if (known) {
			// Teamwork: the object is reserved first. Alone, the reservation
			// answers as it may, and the change is made either way.
			GS::Array<API_Guid> reserve;
			reserve.Push (guid);
			ACAPI_AddOnObject_ReserveObjects (reserve, nullptr);
			return ACAPI_AddOnObject_ModifyObject (guid, nullptr, &handle);
		}
		return ACAPI_AddOnObject_CreateObject (stored, handle, &guid);
	});
	BMKillHandle (&handle);
	if (err != NoError) {
		return Failed ("Archicad would not keep '" + name + "' in the project.", err);
	}
	GS::ObjectState result = Succeeded ();
	result.Add ("created", !known);
	return result;
}

GS::String GetProjectDataCommand::GetName () const		{ return "GetProjectData"; }

GS::Optional<GS::UniString> GetProjectDataCommand::GetInputParametersSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"name": { "type": "string", "description": "What the text was kept under." }
		},
		"additionalProperties": false,
		"required": ["name"]
	})");
}

GS::Optional<GS::UniString> GetProjectDataCommand::GetResponseSchema () const
{
	return GS::UniString (R"({
		"type": "object",
		"properties": {
			"success": { "type": "boolean" },
			"found": { "type": "boolean" },
			"content": { "type": "string" },
			"error": { "type": "object" }
		}
	})");
}

GS::ObjectState GetProjectDataCommand::Execute (const GS::ObjectState& parameters,
												GS::ProcessControl& /*processControl*/) const
{
	GS::UniString name;
	if (!parameters.Get ("name", name) || name.IsEmpty ()) {
		return Failed ("Project data needs a name.", APIERR_BADPARS);
	}
	API_Guid guid = APINULLGuid;
	if (ACAPI_AddOnObject_GetObjectGuidFromName (StoredName (name), &guid) != NoError || guid == APINULLGuid) {
		GS::ObjectState result = Succeeded ();
		result.Add ("found", false);
		return result;
	}
	GS::UniString objectName;
	GSHandle content = nullptr;
	const GSErrCode err = ACAPI_AddOnObject_GetObjectContent (guid, &objectName, &content);
	if (err != NoError || content == nullptr) {
		BMKillHandle (&content);
		return Failed ("Archicad would not hand over '" + name + "'.", err != NoError ? err : APIERR_GENERAL);
	}
	const GSSize size = BMGetHandleSize (content);
	GS::Array<char> bytes;
	bytes.SetSize (static_cast<USize> (size) + 1);
	if (size > 0) {
		memcpy (bytes.GetContent (), *content, static_cast<size_t> (size));
	}
	bytes[static_cast<UIndex> (size)] = '\0';
	BMKillHandle (&content);

	GS::ObjectState result = Succeeded ();
	result.Add ("found", true);
	result.Add ("content", GS::UniString (bytes.GetContent (), CC_UTF8));
	return result;
}

}		// namespace Loriini
