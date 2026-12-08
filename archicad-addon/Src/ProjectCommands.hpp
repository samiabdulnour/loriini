// Where the tool is standing, and what it can see from there.
//
// Four commands, closing four recorded walls that all turned out to have the
// same shape: Archicad's C++ API has the call, and its JSON API never exposed
// it, so the Python side had to simulate the answer and then live with the
// simulation drifting.
//
//   GetCurrentDatabase        D63, D64. Tapir has no `GetCurrentDatabase`,
//                             `GetCurrentWindow` or `GetDatabases`, so the
//                             tool remembers where it last went and is wrong
//                             the moment anybody clicks a tab.
//
//   SetCurrentDatabase        D38, and the worksheet that cannot be left. On
//                             Archicad 26 `ChangeWindow` answers
//                             `{"success": true}` and changes nothing, for
//                             `windowType` alone, with `storyIndex`, and with
//                             a floor plan's own `databaseId`. A worksheet
//                             left in front then had to be cleared by hand.
//
//   CreateWorksheet           the same wall from the other side. Tapir's
//                             `CreateWorksheets` works, and drawing into one
//                             made in the same session fails with
//                             -2130313110 before and after `RebuildView`.
//                             Creating it and becoming current in one call is
//                             what makes it drawable.
//
//   ActivateLayerCombination  D59. There is no `ActivateLayerCombination` and
//                             no `SetLayers`, so the tool rewrites every
//                             layer with `CreateLayers` and `overwriteExisting`
//                             to imitate one. `APIEnv_ChangeCurrLayerCombID`
//                             is the call that was missing.
//
//   ModifyLayers              the other half of D59. A layer's hidden and
//                             locked state is two bits in an attribute header,
//                             and `ACAPI_Attribute_Modify` sets them without
//                             recreating the layer.
//
//   RenameAttributes          a name is the one thing about an attribute the
//                             JSON API cannot change: Tapir's `Create*` with
//                             `overwriteExisting` finds the attribute *by* its
//                             name, so a new name makes a new attribute. Asked
//                             8 December 2026, to put a Czech project into
//                             English: layers, combinations, fills, lines,
//                             composites, surfaces, building materials,
//                             profiles, pen sets and the rest, each renamed
//                             in place with its definition read and written
//                             back whole.
//
//   RenameDatabase            a section's, elevation's, detail's or worksheet's
//                             name and reference ID. The Project Map's
//                             RenameNavigatorItem answers success for these
//                             and changes nothing: the name belongs to the
//                             database, not the navigator item.
//
//   GetGraphicOverrideCombinations
//                             Tapir can pin a view to an override combination
//                             by name and has no way to list them, so the
//                             window could only offer a text box to type one.
//
//   GetPlace                  D135. Archicad works a sun given by date out in
//                             the project location's own time zone, which
//                             Tapir's `GetGeoLocation` leaves out, so a 3D
//                             Document asked for at 09:00 was drawn at the
//                             09:00 of whatever zone the project kept. This
//                             reports the whole `API_PlaceInfo`, the zone
//                             included, so the Python side can hand Archicad
//                             the hour in Archicad's own clock.

#if !defined (LORIINI_PROJECTCOMMANDS_HPP)
#define LORIINI_PROJECTCOMMANDS_HPP

#pragma once

#include "Support.hpp"

namespace Loriini {

// All five are the same shape: a name, two schemas and an `Execute`. The
// namespace, the execution policy and the rest come from `Command`.
#define LORIINI_COMMAND(ClassName)                                                          \
	class ClassName : public Command {                                                      \
	public:                                                                                 \
		virtual GS::String					GetName () const override;                      \
		virtual GS::Optional<GS::UniString>	GetInputParametersSchema () const override;     \
		virtual GS::Optional<GS::UniString>	GetResponseSchema () const override;            \
		virtual GS::ObjectState				Execute (const GS::ObjectState& parameters,     \
													 GS::ProcessControl& processControl) const override; \
	};

LORIINI_COMMAND (GetCurrentDatabaseCommand)
LORIINI_COMMAND (SetCurrentDatabaseCommand)
LORIINI_COMMAND (CreateWorksheetCommand)
LORIINI_COMMAND (ActivateLayerCombinationCommand)
LORIINI_COMMAND (ModifyLayersCommand)
LORIINI_COMMAND (RenameAttributesCommand)
LORIINI_COMMAND (RenameDatabaseCommand)
LORIINI_COMMAND (GetGraphicOverrideCombinationsCommand)
LORIINI_COMMAND (GetPlaceCommand)
LORIINI_COMMAND (GetRenovationFiltersCommand)
LORIINI_COMMAND (SetRenovationFilterCommand)
LORIINI_COMMAND (SetViewDesignOptionsCommand)
LORIINI_COMMAND (SetProjectDataCommand)
LORIINI_COMMAND (GetProjectDataCommand)

#undef LORIINI_COMMAND

}		// namespace Loriini

#endif
